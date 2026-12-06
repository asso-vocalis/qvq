import json
import logging

import requests
from celery import shared_task
from django.contrib.gis.geos import GEOSGeometry, MultiPolygon

from integrations import circonscriptions_legislatives as cl
from integrations import openstreetmap as osm

from .models import Circonscription, TerritoireSenatorial

logger = logging.getLogger(__name__)

# Simplification des contours OSM (degrés, une cinquantaine de mètres) : bien
# plus détaillés que ceux de data.gouv.fr, ils seraient lourds sans gain
# visible sur la carte.
TOLERANCE_SIMPLIFICATION_OSM = 0.0005


def _multipolygon(geometrie):
    """
    `geometrie` en MultiPolygon : un Polygon est encapsulé, et seules les
    parties surfaciques d'une GeometryCollection sont gardées (make_valid()
    peut en renvoyer une, avec des segments résiduels).
    """
    if geometrie.geom_type == "Polygon":
        return MultiPolygon(geometrie, srid=geometrie.srid)
    if geometrie.geom_type == "MultiPolygon":
        return geometrie
    polygones = []
    for partie in geometrie:
        if partie.geom_type in ("Polygon", "MultiPolygon"):
            polygones.extend(_multipolygon(partie))
    return MultiPolygon(polygones, srid=geometrie.srid)


def circonscription_depuis_feature(feature, tolerance=None):
    """
    `(code, defaults)` d'une circonscription depuis une feature GeoJSON. Le
    numéro vient de `codeCirconscription` (sans le code département), plus
    sûr que le libellé. Géométrie en MultiPolygon, réparée si invalide et
    simplifiée si `tolerance` est donnée (contours OSM). Fonction pure.
    """
    proprietes = feature["properties"]
    code_departement = proprietes["codeDepartement"]
    code = proprietes["codeCirconscription"]
    numero = int(code.removeprefix(code_departement))

    geometrie = _geometrie(feature["geometry"], tolerance)

    defaults = {
        "departement_code": code_departement,
        "departement_nom": proprietes["nomDepartement"],
        "numero": numero,
        "geometrie": geometrie,
    }
    return code, defaults


def _geometrie(geojson, tolerance=None):
    """
    MultiPolygon valide, simplifié si `tolerance`, depuis une géométrie GeoJSON. Fonction pure.
    """
    geometrie = GEOSGeometry(json.dumps(geojson), srid=4326)
    if not geometrie.valid:
        geometrie = geometrie.make_valid()
    if tolerance:
        geometrie = geometrie.simplify(tolerance, preserve_topology=True)
    return _multipolygon(geometrie)


def territoires_depuis_geometries(geometrie_circonscription, territoires):
    """
    Répartit les îles de la circonscription entre les territoires
    sénatoriaux, chacune au plus proche : `{nom: MultiPolygon}`. Découper la
    circonscription elle-même, plutôt que reprendre les contours des
    territoires, qui oublient quelques îlots, garantit qu'un clic n'importe
    où dans la circonscription trouve son sénateur. Fonction pure.
    """
    parties = {nom: [] for nom in territoires}
    for partie in geometrie_circonscription:
        nom = min(territoires, key=lambda n: territoires[n].distance(partie))
        parties[nom].append(partie)
    return {
        nom: MultiPolygon(polygones, srid=geometrie_circonscription.srid)
        for nom, polygones in parties.items()
        if polygones
    }


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_circonscriptions_depuis_source(self):
    """
    Importe les circonscriptions législatives depuis data.gouv.fr.

    Déclenchement : manuel uniquement ; les contours ne changent qu'à un
    redécoupage électoral.

    Effets de bord : télécharge le GeoJSON des contours ; upsert de
    Circonscription sur `code`, ligne à ligne vu le faible volume. Aucune
    suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement ;
    une erreur de format remonte aussitôt.
    """
    try:
        crees = mis_a_jour = 0
        for feature in cl.iter_circonscriptions():
            code, defaults = circonscription_depuis_feature(feature)
            _, cree = Circonscription.objects.update_or_create(code=code, defaults=defaults)
            crees += cree
            mis_a_jour += not cree
    except requests.RequestException as exc:
        logger.warning(
            "importer_circonscriptions_depuis_source: erreur réseau, nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_circonscriptions_depuis_source: %s créées, %s mises à jour",
        crees,
        mis_a_jour,
    )
    return {"status": "ok", "crees": crees, "mis_a_jour": mis_a_jour}


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_circonscriptions_outre_mer_depuis_osm(self):
    """
    Importe depuis OpenStreetMap les circonscriptions absentes de
    data.gouv.fr (Nouvelle-Calédonie, Polynésie française, Wallis-et-Futuna,
    Saint-Barthélemy et Saint-Martin) et les territoires sénatoriaux de
    Saint-Barthélemy et Saint-Martin.

    Déclenchement : manuel uniquement, indépendamment de l'import
    data.gouv.fr (circonscriptions disjointes).

    Effets de bord : une requête OSM par relation ; upsert de Circonscription
    et de TerritoireSenatorial ; supprime les territoires sénatoriaux qui ne
    sont plus attendus. Tout est téléchargé avant la première écriture.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement ;
    une erreur de format ou de géométrie remonte aussitôt.
    """
    try:
        features = list(osm.iter_circonscriptions())
        territoires_bruts = list(osm.iter_territoires())
    except requests.RequestException as exc:
        logger.warning(
            "importer_circonscriptions_outre_mer_depuis_osm: erreur réseau, "
            "nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    crees = mis_a_jour = 0
    circonscriptions = {}
    for feature in features:
        code, defaults = circonscription_depuis_feature(feature, TOLERANCE_SIMPLIFICATION_OSM)
        circonscriptions[code], cree = Circonscription.objects.update_or_create(
            code=code, defaults=defaults
        )
        crees += cree
        mis_a_jour += not cree

    geometries_territoires = {}
    for code, nom, geojson in territoires_bruts:
        geometries_territoires.setdefault(code, {})[nom] = _geometrie(geojson)
    nombre_territoires = 0
    for code, circonscription in circonscriptions.items():
        territoires = {}
        if code in geometries_territoires:
            territoires = territoires_depuis_geometries(
                circonscription.geometrie, geometries_territoires[code]
            )
        for nom, geometrie in territoires.items():
            TerritoireSenatorial.objects.update_or_create(
                circonscription=circonscription,
                departement_nom=nom,
                defaults={"geometrie": geometrie},
            )
        nombre_territoires += len(territoires)
        circonscription.territoires_senatoriaux.exclude(departement_nom__in=territoires).delete()

    logger.info(
        "importer_circonscriptions_outre_mer_depuis_osm: %s créées, %s mises à jour, "
        "%s territoires sénatoriaux",
        crees,
        mis_a_jour,
        nombre_territoires,
    )
    return {
        "status": "ok",
        "crees": crees,
        "mis_a_jour": mis_a_jour,
        "territoires_senatoriaux": nombre_territoires,
    }
