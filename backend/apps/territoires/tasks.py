import json
import logging
from collections import defaultdict

import requests
from celery import shared_task
from django.contrib.gis.geos import GEOSGeometry, MultiPolygon
from django.db import connection

from integrations import circonscriptions_legislatives as cl
from integrations import contours_administratifs as ca
from integrations import senat as sn

from .models import Commune, Departement, Epci, Region

logger = logging.getLogger(__name__)

# Upsert par lots : les communes, une par une, seraient trop lentes.
TAILLE_LOT = 5000

# Modèle de chaque échelon, du plus large au plus fin.
MODELES_PAR_NIVEAU = {
    "regions": Region,
    "departements": Departement,
    "epci": Epci,
    "communes": Commune,
}

# Champs propres à chaque échelon (rattachements aux échelons englobants) et
# propriété de la source qui les porte.
CHAMPS_PAR_NIVEAU = {
    "regions": {},
    "departements": {"region_code": "region"},
    "epci": {},
    "communes": {
        "departement_code": "departement",
        "region_code": "region",
        "epci_code": "epci",
    },
}


def territoire_depuis_feature(feature, niveau):
    """
    `(code, defaults)` d'un territoire depuis une feature GeoJSON, ou None
    sans code. La géométrie est toujours un MultiPolygon : la source alterne
    entre Polygon et MultiPolygon selon les îles. Fonction pure.
    """
    proprietes = feature["properties"]
    code = (proprietes.get("code") or "").strip()
    if not code:
        return None

    geometrie = GEOSGeometry(json.dumps(feature["geometry"]))
    if geometrie.geom_type == "Polygon":
        geometrie = MultiPolygon(geometrie)

    defaults = {"nom": proprietes["nom"], "geometrie": geometrie}
    for champ, propriete in CHAMPS_PAR_NIVEAU[niveau].items():
        defaults[champ] = (proprietes.get(propriete) or "").strip()
    return code, defaults


def _enregistrer_lot(modele, niveau, lot):
    """
    Upsert d'un lot de territoires, géométrie comprise, pour qu'un rejeu
    corrige aussi un contour modifié.
    """
    # Liste dans une variable à part : passée en argument, cette compréhension
    # lève un NameError sous Python 3.14 (compréhensions en ligne, PEP 709).
    objets = [modele(code=code, **defauts) for code, defauts in lot.items()]
    modele.objects.bulk_create(
        objets,
        update_conflicts=True,
        unique_fields=["code"],
        update_fields=["nom", "geometrie", *CHAMPS_PAR_NIVEAU[niveau].keys()],
        batch_size=TAILLE_LOT,
    )
    return len(objets)


def _importer_niveau(niveau):
    """Télécharge et upserte un échelon par lots ; renvoie le nombre de lignes écrites."""
    modele = MODELES_PAR_NIVEAU[niveau]
    upsertees = 0
    lot = {}
    for feature in ca.iter_contours(niveau):
        resultat = territoire_depuis_feature(feature, niveau)
        if resultat is None:
            continue
        code, defaults = resultat
        lot[code] = defaults
        if len(lot) >= TAILLE_LOT:
            upsertees += _enregistrer_lot(modele, niveau, lot)
            lot = {}
    if lot:
        upsertees += _enregistrer_lot(modele, niveau, lot)
    return upsertees


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_contours_administratifs_depuis_source(self):
    """
    Importe les contours des régions, départements, EPCI et communes (Etalab,
    ADMIN EXPRESS), puis les circonscriptions de chaque commune d'après les
    bureaux de vote (rattacher_communes_aux_circonscriptions).

    Déclenchement : manuel uniquement, à chaque nouveau millésime annuel.

    Effets de bord : télécharge les fichiers GeoJSON et la liste des bureaux
    de vote ; upsert en masse des territoires sur `code` ; écrit
    Commune.circonscription_codes. Aucune suppression : un territoire
    disparu garde son dernier contour.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement ;
    une erreur de format ou de géométrie remonte aussitôt. Un échelon en
    échec n'annule pas les précédents.
    """
    try:
        par_niveau = {}
        for niveau in ca.NIVEAUX:
            par_niveau[niveau] = _importer_niveau(niveau)
            logger.info(
                "importer_contours_administratifs_depuis_source: %s — %s contours",
                niveau,
                par_niveau[niveau],
            )
        rattachement = rattacher_communes_aux_circonscriptions()
    except requests.RequestException as exc:
        logger.warning(
            "importer_contours_administratifs_depuis_source: erreur réseau, "
            "nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    return {"status": "ok", "par_niveau": par_niveau, "rattachement": rattachement}
# --------------------------------------------------------------------------
# Précalcul des couleurs de la carte
# --------------------------------------------------------------------------
#
# La couleur politique d'un territoire, trop coûteuse à calculer à chaque
# affichage de la carte, est précalculée dans des colonnes dénormalisées.


# Paris, Lyon et Marseille : les bureaux de vote ne connaissent que la commune,
# la carte affiche aussi les arrondissements, et le centroïde se tromperait
# (Paris 12e tomberait dans le Val-de-Marne). Le numéro de bureau commence par
# celui de l'arrondissement (« 1205 » : 12e) : code INSEE = base + ces deux
# chiffres.
BASE_ARRONDISSEMENTS = {"75056": 75100, "69123": 69380, "13055": 13200}


def _code_arrondissement(bureau):
    """Code INSEE de l'arrondissement d'un bureau de Paris, Lyon ou Marseille, ou None."""
    base = BASE_ARRONDISSEMENTS.get(bureau.get("codeCommune"))
    numero = bureau.get("numeroBureauVote") or ""
    if base is None or len(numero) != 4 or not numero.isdigit() or numero[:2] == "00":
        return None
    return str(base + int(numero[:2]))


def circonscriptions_par_commune(bureaux):
    """
    `{code_commune: [codes de circonscription]}` d'après les bureaux de
    vote : une commune a les circonscriptions de ses bureaux, arrondissements
    de Paris, Lyon et Marseille compris. Les bureaux de l'étranger n'ont pas
    de commune. Fonction pure.
    """
    par_commune = defaultdict(set)
    for bureau in bureaux:
        if bureau.get("codeDepartement") == "ZZ":
            continue
        code_commune = bureau.get("codeCommune")
        code_circonscription = bureau.get("codeCirconscription")
        if code_commune and code_circonscription:
            par_commune[code_commune].add(code_circonscription)
            code_arrondissement = _code_arrondissement(bureau)
            if code_arrondissement:
                par_commune[code_arrondissement].add(code_circonscription)
    return {code: sorted(codes) for code, codes in par_commune.items()}


def _rattachement_par_centroide(codes_communes):
    """
    Repli pour les communes absentes des bureaux de vote (commune nouvelle) :
    la circonscription qui contient le centroïde. Les contours communaux,
    simplifiés, déborderaient sur les circonscriptions voisines ; une commune
    dont le centroïde tombe hors de tout retombe sur le recoupement.
    """
    if not codes_communes:
        return {}
    with connection.cursor() as curseur:
        curseur.execute(
            """
            SELECT c.code, cir.code
            FROM territoires_commune c
            JOIN circonscriptions_circonscription cir
              ON ST_Intersects(cir.geometrie, ST_Centroid(c.geometrie))
            WHERE c.code = ANY(%s)
            """,
            [list(codes_communes)],
        )
        rattachement = {code: [circonscription] for code, circonscription in curseur.fetchall()}
        manquantes = [code for code in codes_communes if code not in rattachement]
        if manquantes:
            curseur.execute(
                """
                SELECT c.code, MIN(cir.code)
                FROM territoires_commune c
                JOIN circonscriptions_circonscription cir
                  ON ST_Intersects(c.geometrie, cir.geometrie)
                WHERE c.code = ANY(%s)
                GROUP BY c.code
                """,
                [manquantes],
            )
            rattachement.update(
                {code: [circonscription] for code, circonscription in curseur.fetchall()}
            )
    return rattachement


def rattacher_communes_aux_circonscriptions():
    """
    Écrit Commune.circonscription_codes : bureaux de vote d'abord, centroïde
    à défaut. Lève `requests.RequestException` si la liste est injoignable,
    pour que la tâche réessaie.
    """
    from apps.circonscriptions.models import Circonscription

    connues = set(Circonscription.objects.values_list("code", flat=True))
    par_liste = {
        code: [c for c in codes if c in connues]
        for code, codes in circonscriptions_par_commune(cl.iter_bureaux_de_vote()).items()
    }
    communes = list(Commune.objects.only("id", "code", "circonscription_codes"))
    sans_liste = [c.code for c in communes if not par_liste.get(c.code)]
    par_centroide = _rattachement_par_centroide(sans_liste)
    for commune in communes:
        commune.circonscription_codes = par_liste.get(commune.code) or par_centroide.get(
            commune.code, []
        )
    Commune.objects.bulk_update(communes, ["circonscription_codes"], batch_size=TAILLE_LOT)
    resultat = {
        "par_liste": len(communes) - len(sans_liste),
        "par_centroide": len(par_centroide),
        "sans_circonscription": len(sans_liste) - len(par_centroide),
        "plusieurs_circonscriptions": sum(len(c.circonscription_codes) > 1 for c in communes),
    }
    logger.info("rattacher_communes_aux_circonscriptions: %s", resultat)
    return resultat


def _sieges_par_parti(elus):
    """
    Trois index `{clé: {sigle: sièges}}` : députés par circonscription,
    sénateurs par département, et les deux confondus par département. Les
    élus sans parti connu sont ignorés : sans couleur, ils fausseraient la
    comparaison.
    """
    par_circonscription = defaultdict(lambda: defaultdict(int))
    senateurs_par_departement = defaultdict(lambda: defaultdict(int))
    par_departement = defaultdict(lambda: defaultdict(int))
    for elu in elus:
        parti = elu.dernier_parti
        if parti is None:
            continue
        par_departement[elu.departement_nom][parti.sigle] += 1
        if elu.chambre == "SENAT":
            senateurs_par_departement[elu.departement_nom][parti.sigle] += 1
        elif elu.numero_circonscription is not None:
            par_circonscription[(elu.departement_nom, elu.numero_circonscription)][parti.sigle] += 1
    return par_circonscription, senateurs_par_departement, par_departement


def _dominant(sigles, positions):
    """
    (sigle, sièges) en tête, ou (None, 0). Égalité départagée par position
    politique puis sigle, pour qu'un territoire ne change pas de couleur
    d'un recalcul à l'autre.
    """
    # Les sénateurs sans groupe comptent dans le total, jamais comme parti
    # dominant : juste après un renouvellement, ils sont nombreux.
    candidats = {sigle: n for sigle, n in sigles.items() if sigle != sn.CODE_GROUPE_AUCUN}
    if not candidats:
        return None, 0
    return min(
        candidats.items(), key=lambda entree: (-entree[1], positions[entree[0]], entree[0])
    )


def _ecrire(modele, objets, champs):
    """Écrit les colonnes calculées par lots."""
    if not objets:
        return 0
    modele.objects.bulk_update(objets, champs, batch_size=TAILLE_LOT)
    return len(objets)


def _detail_par_parti(par_chambre):
    """`{"AN": {sigle: n}, "SENAT": {sigle: n}}` -> `{sigle: {"AN": n, "SENAT": n}}`,
    la forme de `TerritoireAvecSieges.sieges_par_parti` (chambres sans siège omises)."""
    detail = defaultdict(dict)
    for chambre, sigles in sorted(par_chambre.items()):
        for sigle, nombre in sorted(sigles.items()):
            if nombre:
                detail[sigle][chambre] = nombre
    return dict(sorted(detail.items()))


def _colorer(modele, sigles_par_code, positions, couleurs, chambres_par_code=None):
    """Remplit `parti_*` sur toutes les lignes de `modele`, et, si
    `chambres_par_code` est fourni (`{code: {"AN": {sigle: n}, "SENAT": {...}}}`,
    échelons `TerritoireAvecSieges` seulement), `sieges_par_parti`."""
    champs = ["parti_code", "parti_couleur", "parti_sieges", "sieges_total"]
    if chambres_par_code is not None:
        champs.append("sieges_par_parti")
    ecrites = 0
    objets = []
    for territoire in modele.objects.all().only("id", "code", *champs).iterator():
        sigles = sigles_par_code.get(territoire.code, {})
        dominant, sieges = _dominant(sigles, positions)
        territoire.parti_code = dominant or ""
        territoire.parti_couleur = couleurs.get(dominant, "") if dominant else ""
        territoire.parti_sieges = sieges or None
        territoire.sieges_total = sum(sigles.values()) or None
        if chambres_par_code is not None:
            territoire.sieges_par_parti = _detail_par_parti(
                chambres_par_code.get(territoire.code, {})
            )
        objets.append(territoire)
        if len(objets) >= TAILLE_LOT:
            ecrites += _ecrire(modele, objets, champs)
            objets = []
    return ecrites + _ecrire(modele, objets, champs)


def _fusionner(sources):
    """Somme plusieurs `{sigle: sièges}` en un seul (territoire englobant)."""
    total = defaultdict(int)
    for source in sources:
        for sigle, nombre in source.items():
            total[sigle] += nombre
    return total


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def recalculer_cartes_politiques(self):
    """
    Recalcule la couleur politique des cinq échelons de la carte et l'écrit
    dans les colonnes `parti_*`, `sieges_total`, `sieges_par_parti`. Seul
    calculateur de ces couleurs : la carte les lit (voir
    apps.site.views.carte.ContoursTerritoiresView).

    Déclenchement : Celery Beat, chaque jour après les derniers imports
    d'élus et de partis ; ou manuel (après un import manuel ou de contours).

    Effets de bord : mises à jour par lots des cinq tables, sans création ni
    suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle sur erreur réseau ; aucun
    appel externe en pratique, une erreur de calcul remonte aussitôt.
    """
    from apps.circonscriptions.models import Circonscription
    from apps.elus.models import Elu
    from apps.partis.models import Parti

    positions = dict(Parti.objects.values_list("sigle", "position_politique"))
    couleurs = dict(Parti.objects.values_list("sigle", "couleur"))
    elus = list(Elu.objects.filter(mandat_en_cours=True).prefetch_related("appartenances__parti"))
    par_circonscription, senateurs_par_departement, par_departement = _sieges_par_parti(elus)

    # --- Circonscriptions : le député de la circonscription.
    eles_par_code = {
        circonscription.code: par_circonscription.get(
            (circonscription.departement_nom, circonscription.numero), {}
        )
        for circonscription in Circonscription.objects.only("code", "departement_nom", "numero")
    }
    recolores = _colorer(Circonscription, eles_par_code, positions, couleurs)

    # --- Communes : les députés de leur(s) circonscription(s), précalculées
    # à l'import (plusieurs pour une grande ville, voir circonscription_codes).
    sigles_par_commune = {
        code: _fusionner(eles_par_code.get(c, {}) for c in codes)
        for code, codes in Commune.objects.values_list("code", "circonscription_codes")
    }
    recolores += _colorer(Commune, sigles_par_commune, positions, couleurs)

    # --- EPCI : somme des communes membres.
    communes_par_epci = defaultdict(list)
    for code_commune, code_epci in Commune.objects.exclude(epci_code="").values_list(
        "code", "epci_code"
    ):
        communes_par_epci[code_epci].append(code_commune)
    recolores += _colorer(
        Epci,
        {
            code_epci: _fusionner(sigles_par_commune.get(code, {}) for code in codes)
            for code_epci, codes in communes_par_epci.items()
        },
        positions,
        couleurs,
    )

    # --- Départements : les députés des circonscriptions de leurs communes,
    # plus leurs sénateurs. Rattachés par les communes, pas par un code commun :
    # Etalab et l'AN ne numérotent pas l'outre-mer de la même façon.
    codes_departement = list(Departement.objects.values_list("code", flat=True))
    circonscriptions_par_departement = Commune.objects.circonscriptions_par_departement(
        codes_departement
    )
    noms_par_departement = Departement.objects.noms_parlementaires(codes_departement)
    # Chambres séparées pour la légende ; la couleur se décide sur leur somme.
    chambres_par_departement = {}
    for code_departement in codes_departement:
        chambres_par_departement[code_departement] = {
            "AN": _fusionner(
                eles_par_code.get(code_circo, {})
                for code_circo in circonscriptions_par_departement.get(code_departement, ())
            ),
            "SENAT": _fusionner(
                senateurs_par_departement[nom]
                for nom in noms_par_departement.get(code_departement, ())
            ),
        }
    recolores += _colorer(
        Departement,
        {code: _fusionner(chambres.values()) for code, chambres in chambres_par_departement.items()},
        positions,
        couleurs,
        chambres_par_departement,
    )

    # La région est la somme de ses départements, sénateurs compris.

    codes_par_region = defaultdict(set)
    for code, region_code in Departement.objects.values_list("code", "region_code"):
        codes_par_region[region_code].add(code)
    chambres_par_region = {
        region: {
            chambre: _fusionner(
                chambres_par_departement.get(code, {}).get(chambre, {}) for code in codes
            )
            for chambre in ("AN", "SENAT")
        }
        for region, codes in codes_par_region.items()
    }
    recolores += _colorer(
        Region,
        {code: _fusionner(chambres.values()) for code, chambres in chambres_par_region.items()},
        positions,
        couleurs,
        chambres_par_region,
    )

    logger.info("recalculer_cartes_politiques: %s territoires colorés", recolores)
    return {
        "status": "ok",
        "territoires_colores": recolores,
    }
