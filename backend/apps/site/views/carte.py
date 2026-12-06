"""Carte des territoires : élus d'un territoire cliqué, contours GeoJSON et légende par échelon."""
import json
import math
from collections import defaultdict

from django.contrib.gis.geos import Polygon
from django.db import connection
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import render
from django.views.generic import View

from apps.circonscriptions.models import Circonscription
from apps.elus.models import Elu
from apps.elus_territoriaux.models import (
    ECHELON_COMMUNE,
    ECHELON_DEPARTEMENT,
    ECHELON_EPCI,
    ECHELON_REGION,
    EluTerritorial,
)
from apps.partis.models import Parti
from apps.territoires.models import Commune, Departement, Epci, Region

from .commun import _rang_fonction


class TerritoireElusView(View):
    """
    Fiche htmx d'un territoire entier cliqué sur la carte (région,
    département, EPCI, commune ou circonscription), à distinguer de
    RechercheParPointView, qui répond pour un point précis. Chaque échelon a
    ses élus (député par circonscription, sénateurs par département,
    conseillers par collectivité), d'où une résolution par niveau.
    """

    def get(self, request):
        niveau = request.GET.get("niveau", "")
        code = request.GET.get("code", "")
        if niveau not in MODELES_PAR_NIVEAU_CARTE or not code:
            return render(
                request,
                "site/_fiche_territoire_fragment.html",
                {"erreur": "Territoire inconnu."},
            )

        try:
            territoire = MODELES_PAR_NIVEAU_CARTE[niveau].objects.get(code=code)
        except MODELES_PAR_NIVEAU_CARTE[niveau].DoesNotExist:
            return render(
                request,
                "site/_fiche_territoire_fragment.html",
                {"erreur": "Territoire introuvable."},
            )

        contexte = {
            "niveau": niveau,
            "libelle_niveau": NIVEAUX_CARTE_LIBELLES[niveau],
            "territoire": territoire,
            "libelle": _libelle_territoire(territoire, niveau),
            **_elus_territoire(niveau, territoire),
        }
        # Le lien « Qui me représente ici ? » reprend le point cliqué, pas le
        # centre du territoire, qui peut couvrir plusieurs circonscriptions.
        contexte.update(_coordonnees_clic(request))
        return render(request, "site/_fiche_territoire_fragment.html", contexte)


def _libelle_territoire(territoire, niveau):
    """Titre du territoire : département et numéro pour une circonscription, nom sinon."""
    if niveau == "circonscriptions":
        return f"{territoire.departement_nom} — {territoire.numero}e circonscription"
    return territoire.nom


def _coordonnees_clic(request):
    """`lat`/`lon` du clic, à 5 décimales (le mètre) pour garder une URL lisible."""
    lat, lon = request.GET.get("lat", ""), request.GET.get("lon", "")
    try:
        return {"lat": f"{float(lat):.5f}", "lon": f"{float(lon):.5f}"}
    except (TypeError, ValueError):
        return {"lat": "", "lon": ""}


def _elus_territoire(niveau, territoire):
    """
    Les élus d'un territoire selon son échelon. Les listes ne sont jamais
    tronquées : le gabarit replie les longues.
    """
    if niveau == "circonscriptions":
        return _elus_circonscription(territoire)
    if niveau == "departements":
        return _elus_departement(territoire)
    if niveau == "regions":
        return _elus_region(territoire)
    if niveau == "communes":
        return _elus_commune(territoire)
    if niveau == "epci":
        return _elus_epci(territoire)
    return {}


def _elus_par_cle():
    """
    Parlementaires en mandat indexés par circonscription
    (`(departement_nom, numero)`) et par département, en une requête, parti
    préchargé.
    """
    par_circonscription = defaultdict(list)
    par_departement = defaultdict(list)
    elus = Elu.objects.filter(mandat_en_cours=True).prefetch_related("appartenances__parti")
    for elu in elus:
        par_departement[elu.departement_nom].append(elu)
        if elu.numero_circonscription is not None:
            par_circonscription[(elu.departement_nom, elu.numero_circonscription)].append(elu)
    return par_circonscription, par_departement


def _noms_departement_par_code(codes_departement):
    """
    `{code département: {Elu.departement_nom}}` : les libellés que portent
    les parlementaires de chaque département, outre-mer compris (voir
    `Departement.objects.noms_parlementaires`). Le rattachement passe par le
    code, jamais par le libellé.
    """
    return Departement.objects.noms_parlementaires(codes_departement)


def _elus_circonscription(territoire):
    deputes = list(
        Elu.objects.filter(
            chambre="AN",
            mandat_en_cours=True,
            departement_nom=territoire.departement_nom,
            numero_circonscription=territoire.numero,
        ).prefetch_related("appartenances__parti")
    )
    senateurs = list(
        Elu.objects.filter(
            chambre="SENAT",
            mandat_en_cours=True,
            departement_nom=territoire.departement_nom,
        ).prefetch_related("appartenances__parti")
    )
    return {"deputes": deputes, "senateurs": senateurs}


def _elus_departement(territoire):
    _, par_departement = _elus_par_cle()
    # Par code et non par le nom Etalab du département : « Alsace » côté
    # Etalab, « Bas-Rhin » côté élus ; et Saint-Barthélemy n'a pas le même
    # libellé chez son député (« Saint-Barthélemy et Saint-Martin »).
    noms = _noms_departement_par_code([territoire.code]).get(territoire.code, set())
    elus = list(
        {elu.pk: elu for nom in sorted(noms) for elu in par_departement.get(nom, [])}.values()
    )
    return {
        "deputes": [elu for elu in elus if elu.chambre == "AN"],
        "senateurs": [elu for elu in elus if elu.chambre == "SENAT"],
        "conseillers": sorted(
            EluTerritorial.objects.filter(
                echelon=ECHELON_DEPARTEMENT, departement_code=territoire.code
            ),
            key=_rang_fonction,
        ),
        "echelon_conseil": "Conseil départemental",
    }


def _elus_region(territoire):
    codes_departement = Departement.objects.filter(region_code=territoire.code).values_list(
        "code", flat=True
    )
    _, par_departement = _elus_par_cle()
    noms_par_code = _noms_departement_par_code(list(codes_departement))
    elus = [
        elu
        for code in codes_departement
        for nom in noms_par_code.get(code, ())
        for elu in par_departement.get(nom, [])
    ]
    return {
        "deputes": [elu for elu in elus if elu.chambre == "AN"],
        "senateurs": [elu for elu in elus if elu.chambre == "SENAT"],
        "conseillers": sorted(
            EluTerritorial.objects.filter(echelon=ECHELON_REGION, region_code=territoire.code),
            key=_rang_fonction,
        ),
        "echelon_conseil": "Conseil régional",
    }


def _elus_commune(territoire):
    par_circonscription, par_departement = _elus_par_cle()
    # Circonscriptions de la commune précalculées d'après les bureaux de vote
    # (apps.territoires.tasks) : le recoupement de contours simplifiés en
    # trouverait de trop. Une grande ville a ainsi tous ses députés.
    circonscriptions = Circonscription.objects.filter(
        code__in=territoire.circonscription_codes
    ).prefetch_related("territoires_senatoriaux").order_by("numero")
    deputes = []
    noms_senat = set()
    for circonscription in circonscriptions:
        deputes += par_circonscription.get(
            (circonscription.departement_nom, circonscription.numero), []
        )
        # Saint-Barthélemy et Saint-Martin ont chacune leur sénateur ;
        # ailleurs, les sénateurs portent le département de la circonscription.
        if circonscription.territoires_senatoriaux.all():
            noms_senat.add(
                circonscription.territoire_senatorial(territoire.geometrie.point_on_surface)
            )
        else:
            noms_senat.add(circonscription.departement_nom)
    senateurs = [
        elu
        for nom in sorted(noms_senat)
        for elu in par_departement.get(nom, [])
        if elu.chambre == "SENAT"
    ]
    return {
        "deputes": deputes,
        "senateurs": senateurs,
        "conseillers": sorted(
            EluTerritorial.objects.filter(echelon=ECHELON_COMMUNE, commune_code=territoire.code),
            key=_rang_fonction,
        ),
        "echelon_conseil": "Conseil municipal",
    }


def _elus_epci(territoire):
    # Le code de l'EPCI est son SIREN, que le RNE porte aussi.
    return {
        "conseillers": sorted(
            EluTerritorial.objects.filter(echelon=ECHELON_EPCI, epci_siren=territoire.code),
            key=_rang_fonction,
        ),
        "echelon_conseil": "Conseil communautaire",
    }


# Échelons de la carte, du plus large au plus fin, dans l'ordre du sélecteur.
# Par défaut la région, seule lisible sur la France entière ; le niveau ne
# change jamais tout seul au zoom, c'est le visiteur qui choisit.
NIVEAUX_CARTE = (
    # (valeur, libellé complet, libellé court pour les puces posées sur la carte)
    ("regions", "Régions", "Régions"),
    ("departements", "Départements", "Départements"),
    ("epci", "EPCI (intercommunalités)", "EPCI"),
    ("communes", "Communes", "Communes"),
    ("circonscriptions", "Circonscriptions", "Circonscriptions"),
)
# Libellé complet pour le sélecteur et les annonces, court pour les puces
# posées sur la carte (cinq libellés longs ne tiennent pas sur une ligne).
NIVEAUX_CARTE_COURTS = {valeur: court for valeur, _, court in NIVEAUX_CARTE}
NIVEAUX_CARTE_LIBELLES = {valeur: libelle for valeur, libelle, _ in NIVEAUX_CARTE}
NIVEAU_CARTE_DEFAUT = "regions"

NIVEAUX_PUCES_CARTE = tuple(
    (valeur, NIVEAUX_CARTE_COURTS[valeur]) for valeur, _, _ in NIVEAUX_CARTE
)

# « Zoomez pour afficher les EPCI. » : forme non déductible du libellé court.
_FORME_INVITE_ZOOM = {
    "regions": "les régions",
    "departements": "les départements",
    "epci": "les EPCI",
    "communes": "les communes",
    "circonscriptions": "les circonscriptions",
}

# Modèle des contours de chaque échelon : territoires administratifs
# (apps.territoires) et découpage électoral (apps.circonscriptions).
MODELES_PAR_NIVEAU_CARTE = {
    "regions": Region,
    "departements": Departement,
    "epci": Epci,
    "communes": Commune,
    "circonscriptions": Circonscription,
}

# Tolérance de simplification minimale par échelon, en degrés.
_TOLERANCE_PLANCHER = {
    "regions": 0.004,
    "departements": 0.002,
    "epci": 0.001,
    "communes": 0.0005,
    "circonscriptions": 0.0005,
}

# Points conservés sur la plus grande dimension de la vue : c'est cette règle,
# plus que le plancher, qui borne le poids d'une vue nationale.
_POINTS_PAR_DIMENSION_VUE = 300

# Étendue de vue (degrés) au-delà de laquelle un échelon fin serait illisible
# et trop lourd : on ne renvoie alors rien, avec une invite à zoomer.
_ETENDUE_MAX_PAR_NIVEAU = {
    "regions": None,
    "departements": None,
    "epci": 6.0,
    "communes": 2.0,
    "circonscriptions": None,
}


def _bbox_depuis_requete(request):
    """
    Fenêtre visible `bbox=ouest,sud,est,nord`, ou None si elle est absente
    ou invalide. `float()` accepte « nan » et « inf », que GEOS refuserait
    ensuite : on les écarte ici.
    """
    try:
        bbox = tuple(float(valeur) for valeur in request.GET["bbox"].split(","))
    except (KeyError, ValueError):
        return None
    if len(bbox) != 4 or not all(math.isfinite(valeur) for valeur in bbox):
        return None
    return bbox


def _tolerance(niveau, bbox):
    """Tolérance de simplification (degrés) pour l'échelon et la vue donnés."""
    etendue = max(bbox[2] - bbox[0], bbox[3] - bbox[1])
    return max(_TOLERANCE_PLANCHER[niveau], etendue / _POINTS_PAR_DIMENSION_VUE)


# Table et expression SQL du libellé de chaque échelon.
_TABLES_PAR_NIVEAU = {
    "regions": ("territoires_region", "nom"),
    "departements": ("territoires_departement", "nom"),
    "epci": ("territoires_epci", "nom"),
    "communes": ("territoires_commune", "nom"),
    "circonscriptions": (
        "circonscriptions_circonscription",
        "departement_nom || ' — ' || numero || 'e circonscription'",
    ),
}

# Contours d'un échelon : sélection par l'index spatial (`&&`) et
# simplification en base.
_CONTOURS_SQL = {
    niveau: f"""
        SELECT code,
               {libelle} AS libelle,
               parti_code,
               parti_couleur,
               ST_AsGeoJSON(ST_Simplify(geometrie, %s, true)) AS geometrie
        FROM {table}
        WHERE geometrie && ST_MakeEnvelope(%s, %s, %s, %s, 4326)
    """
    for niveau, (table, libelle) in _TABLES_PAR_NIVEAU.items()
}


class ContoursTerritoiresView(View):
    """
    Contours GeoJSON des territoires d'un échelon dans la fenêtre visible,
    pour la carte MapLibre. La couleur politique n'est pas calculée ici :
    elle est précalculée chaque nuit (colonnes `parti_*`, voir
    apps.territoires.tasks.recalculer_cartes_politiques). Réservé au site :
    l'API publique expose les mêmes données sans géométrie.
    """

    def get(self, request):
        bbox = _bbox_depuis_requete(request)
        if bbox is None:
            return JsonResponse({"type": "FeatureCollection", "features": []})

        niveau = request.GET.get("niveau", NIVEAU_CARTE_DEFAUT)
        if niveau not in MODELES_PAR_NIVEAU_CARTE:
            niveau = NIVEAU_CARTE_DEFAUT

        etendue_max = _ETENDUE_MAX_PAR_NIVEAU[niveau]
        if etendue_max is not None and max(bbox[2] - bbox[0], bbox[3] - bbox[1]) > etendue_max:
            # Vue trop large : aucun contour, et une phrase reprise telle quelle
            # par le lecteur d'écran.
            return JsonResponse(
                {
                    "type": "FeatureCollection",
                    "features": [],
                    "message": f"Zoomez pour afficher {_FORME_INVITE_ZOOM[niveau]}.",
                }
            )

        tolerance = _tolerance(niveau, bbox)
        with connection.cursor() as curseur:
            # Tolérance en degrés : la simplification se fait avant toute
            # reprojection, sinon elle ne simplifierait presque rien.
            curseur.execute(
                _CONTOURS_SQL[niveau], [tolerance, bbox[0], bbox[1], bbox[2], bbox[3]]
            )
            lignes = curseur.fetchall()
        features = [
            {
                "type": "Feature",
                "id": code,
                "properties": {
                    "code": code,
                    "libelle": libelle,
                    "parti_code": parti_code,
                    "parti_couleur": parti_couleur,
                },
                "geometry": json.loads(geometrie),
            }
            for code, libelle, parti_code, parti_couleur, geometrie in lignes
        ]
        return JsonResponse({"type": "FeatureCollection", "features": features})


class TerritoiresLegendeView(View):
    """
    Légende de la vue : pour chaque parti, ses députés et sénateurs dans la
    zone visible et le nombre de territoires de l'échelon où il est en tête.

    Les sièges se comptent sur l'échelon qui les partitionne, pour ne jamais
    compter un élu deux fois : régions ou départements (députés et
    sénateurs), sinon circonscriptions (députés seuls, les sénateurs ne se
    rattachant pas à une commune). Députés et sénateurs restent séparés.
    """

    def get(self, request):
        niveau = request.GET.get("niveau", NIVEAU_CARTE_DEFAUT)
        if niveau not in MODELES_PAR_NIVEAU_CARTE:
            niveau = NIVEAU_CARTE_DEFAUT
        bbox = _bbox_depuis_requete(request)
        if bbox is None:
            return JsonResponse({"niveau": niveau, "partis": []})

        boite = Polygon.from_bbox(bbox)
        boite.srid = 4326
        modele = MODELES_PAR_NIVEAU_CARTE[niveau]
        territoires = dict(
            modele.objects.filter(geometrie__intersects=boite)
            .exclude(parti_code="")
            .values("parti_code")
            .annotate(nombre=Count("id"))
            .values_list("parti_code", "nombre")
        )
        deputes = defaultdict(int)
        senateurs = defaultdict(int)
        if niveau in ("regions", "departements"):
            for detail in modele.objects.filter(geometrie__intersects=boite).values_list(
                "sieges_par_parti", flat=True
            ):
                for sigle, chambres in detail.items():
                    deputes[sigle] += chambres.get("AN", 0)
                    senateurs[sigle] += chambres.get("SENAT", 0)
        else:
            deputes.update(
                Circonscription.objects.filter(geometrie__intersects=boite)
                .exclude(parti_code="")
                .values("parti_code")
                .annotate(nombre=Count("id"))
                .values_list("parti_code", "nombre")
            )
        sigles = {s for s in set(deputes) | set(senateurs) if deputes[s] or senateurs[s]}
        sigles |= set(territoires)
        couleurs = dict(Parti.objects.filter(sigle__in=sigles).values_list("sigle", "couleur"))

        def ordre(sigle):
            return (-(deputes[sigle] + senateurs[sigle]), -territoires.get(sigle, 0), sigle)

        return JsonResponse(
            {
                "niveau": niveau,
                "partis": [
                    {
                        "sigle": sigle,
                        "couleur": couleurs.get(sigle, ""),
                        "deputes": deputes[sigle],
                        "senateurs": senateurs[sigle],
                        "territoires": territoires.get(sigle, 0),
                    }
                    for sigle in sorted(sigles, key=ordre)
                ],
            }
        )
