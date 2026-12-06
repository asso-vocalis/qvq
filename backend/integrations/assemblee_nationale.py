"""
Open data de l'Assemblée nationale (data.assemblee-nationale.fr), pour les
imports de apps.elus, apps.partis, apps.scrutins et apps.votes.

Seul ce module connaît les URLs et le JSON de la source (zips de fichiers
JSON convertis depuis du XML, voir texte() et comme_liste()) ; les tâches
reçoivent des dicts.

Chaque iter_*() retélécharge son archive : plus simple qu'un cache partagé,
et acceptable pour un import quotidien.
"""

import io
import json
import re
import tempfile
import zipfile
from datetime import date

import requests
from urllib3.util import Retry

# Législature courante, importée chaque jour. Les antérieures sont un choix
# de périmètre : la source remonte à la XIe.
LEGISLATURE = "17"
LEGISLATURES_ANTERIEURES = ["14", "15", "16"]

# Début de la législature courante (organe PO838901), pour reconnaître un
# texte resté en plan à la législature précédente : à changer avec LEGISLATURE.
DEBUT_LEGISLATURE = date(2024, 7, 1)

# Avant la 16e, les archives scrutins et dossiers portent le numéro romain
# en suffixe (« Scrutins_XV.json.zip »).
_SUFFIXE_LEGISLATURE = {"14": "_XIV", "15": "_XV"}

_BASE_URL = "https://data.assemblee-nationale.fr/static/openData/repository"

# Un fichier par député (avec ses mandats) et par organe référencé. Ne
# contient que les mandats actifs : l'historique passe par l'archive suivante.
URL_ACTEURS_MANDATS_ORGANES = (
    f"{_BASE_URL}/{LEGISLATURE}/amo/deputes_actifs_mandats_actifs_organes/"
    f"AMO10_deputes_actifs_mandats_actifs_organes.json.zip"
)

# Tous les acteurs et mandats depuis la XIe législature, chaque mandat
# portant sa `legislature` : un seul téléchargement pour toutes les
# législatures antérieures. Le numéro dans le chemin est sans effet (même
# contenu quelle que soit sa valeur).
URL_ACTEURS_MANDATS_ORGANES_HISTORIQUE = (
    f"{_BASE_URL}/{LEGISLATURE}/amo/tous_acteurs_mandats_organes_xi_legislature/"
    f"AMO30_tous_acteurs_tous_mandats_tous_organes_historique.json.zip"
)


def _url_scrutins(legislature):
    suffixe = _SUFFIXE_LEGISLATURE.get(legislature, "")
    return f"{_BASE_URL}/{legislature}/loi/scrutins/Scrutins{suffixe}.json.zip"


URL_SCRUTINS = _url_scrutins(LEGISLATURE)


# Contient aussi des dossiers d'autres législatures, référencés par ceux de
# la législature demandée : l'appelant ne garde que les Lois déjà connues.
def _url_dossiers_legislatifs(legislature):
    suffixe = _SUFFIXE_LEGISLATURE.get(legislature, "")
    return (
        f"{_BASE_URL}/{legislature}/loi/dossiers_legislatifs/"
        f"Dossiers_Legislatifs{suffixe}.json.zip"
    )


URL_DOSSIERS_LEGISLATIFS = _url_dossiers_legislatifs(LEGISLATURE)

# Même rangement et même schéma que la législature courante. La 14e est
# exclue : fichier unique, schéma différent, regroupement par texte (voir
# docs/architecture.md).
LEGISLATURES_ANTERIEURES_AMENDEMENTS = ["15", "16"]

# (dossier, fichier) de l'archive amendements quand il diffère du chemin
# actuel (« amendements_div_legis/Amendements.json.zip »).
_CHEMIN_AMENDEMENTS_LEGISLATURE = {
    "14": ("amendements_legis_XIV", "Amendements_XIV.json.zip"),
    "15": ("amendements_legis", "Amendements_XV.json.zip"),
}


def _url_amendements(legislature):
    dossier, fichier = _CHEMIN_AMENDEMENTS_LEGISLATURE.get(
        legislature, ("amendements_div_legis", "Amendements.json.zip")
    )
    return f"{_BASE_URL}/{legislature}/loi/{dossier}/{fichier}"


# Rangés par dossier puis par texte (« json/<dossier>/<texte>/<amendement>.json »).
URL_AMENDEMENTS = _url_amendements(LEGISLATURE)

# Archives volumineuses ; les retries sont gérés par les tâches.
TIMEOUT_SECONDES = 120


def texte(valeur):
    """
    Valeur d'un champ scalaire, qui vaut soit une chaîne, soit
    {"#text": ..., "@xsi:type": ...} quand le XML d'origine était typé.
    """
    if isinstance(valeur, dict):
        return valeur.get("#text")
    return valeur


# Lien vers le dossier du Sénat (`titreDossier.senatChemin`), sous ses deux
# formats (« dossier-legislatif » et « dossierleg »).
_RE_CHEMIN_DOSSIER_SENAT = re.compile(r"/(?:dossier-legislatif|dossierleg)/([^/]+?)\.html")


def slug_dossier_senat(dossier):
    """
    Identifiant senat.fr du même texte (« pjl25-635 », comme l'identifiant
    d'une Loi importée du Sénat), ou None.
    """
    chemin = texte((dossier.get("titreDossier") or {}).get("senatChemin"))
    match = _RE_CHEMIN_DOSSIER_SENAT.search(chemin or "")
    return match.group(1) if match else None


def comme_liste(valeur):
    """
    Toujours une liste : la conversion XML -> JSON réduit une liste d'un seul
    élément à l'élément lui-même.
    """
    if valeur is None:
        return []
    return valeur if isinstance(valeur, list) else [valeur]


def _telecharger_zip_json(url, prefixe_chemin):
    """Parse un à un les fichiers JSON du zip dont le chemin commence par `prefixe_chemin`."""
    reponse = requests.get(url, timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(reponse.content)) as archive:
        for nom in archive.namelist():
            if not nom.startswith(prefixe_chemin) or not nom.endswith(".json"):
                continue
            with archive.open(nom) as fichier:
                yield json.load(fichier)


# Archives scrutins et dossiers en un seul fichier JSON, au lieu d'un
# fichier par élément.
_ARCHIVES_MONOFICHIER = {"14"}


def _telecharger_json_monofichier(url):
    """Contenu parsé de l'unique fichier JSON d'une archive _ARCHIVES_MONOFICHIER."""
    reponse = requests.get(url, timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(reponse.content)) as archive:
        (nom,) = archive.namelist()
        with archive.open(nom) as fichier:
            return json.load(fichier)


def iter_acteurs():
    """Un élément par député (actif) de la législature courante."""
    for contenu in _telecharger_zip_json(URL_ACTEURS_MANDATS_ORGANES, "json/acteur/"):
        yield contenu["acteur"]


def iter_organes():
    """Organes référencés par les députés actifs (groupes : `codeType == "GP"`)."""
    for contenu in _telecharger_zip_json(URL_ACTEURS_MANDATS_ORGANES, "json/organe/"):
        yield contenu["organe"]


def iter_acteurs_et_organes():
    """
    `("acteur", dict)` ou `("organe", dict)` pour chaque fichier de l'archive
    des députés actifs, en un seul téléchargement : un député ne référence
    ses commissions que par leur uid, décrit dans les organes. Ordre des
    fichiers non garanti : l'appelant regroupe avant de rapprocher.
    """
    for contenu in _telecharger_zip_json(URL_ACTEURS_MANDATS_ORGANES, "json/"):
        if "acteur" in contenu:
            yield "acteur", contenu["acteur"]
        elif "organe" in contenu:
            yield "organe", contenu["organe"]


# Photos des députés : publiées sur le site de l'Assemblée mais absentes de
# l'open data, à cette adresse construite depuis l'uid sans son préfixe
# (« PA793214 » → « 793214 »). Format carré, celui de la fiche.
_URL_PHOTO_DEPUTE = "https://www.assemblee-nationale.fr/dyn/static/tribun/{legislature}/photos/carre/{numero}.jpg"


def url_fiche_depute(uid):
    """Page officielle du député `uid` (« PA… ») sur le site de l'Assemblée."""
    return f"https://www.assemblee-nationale.fr/dyn/deputes/{uid}"


def url_organe(uid):
    """
    Page de l'organe `uid` (« PO… ») sur le site de l'Assemblée, qui redirige
    vers son adresse lisible (commission, groupe d'études ou d'amitié).
    """
    return f"https://www.assemblee-nationale.fr/dyn/org/{uid}"


# Référence d'un document parlementaire dans les dossiers AN : type (PION,
# PRJL, RAPP...), chambre, législature (AN) ou code de session (Sénat), puis
# B (texte), BTC (texte de commission) ou BTA (texte adopté) et le numéro.
_RE_REF_DOCUMENT = re.compile(r"^([A-Z]{4})(AN|SN)R\d+[LS]\d+(BTA|BTC|B)(\d+)$")

_PAGE_SENAT_PAR_TYPE = {"PION": "ppl", "PRJL": "pjl"}


def _ref_document(ref):
    """`(type, chambre, nature, numéro)` d'une référence de document, ou None."""
    match = _RE_REF_DOCUMENT.match(ref or "")
    if match is None:
        return None
    type_document, chambre, nature, numero = match.groups()
    return type_document, chambre, nature, int(numero)


def url_document(ref, jour):
    """
    Page officielle du texte `ref` (« PIONANR5L17BTA0266 »), daté du `jour`
    de son étape, ou "" pour un autre document : un rapport ou un avis en
    plusieurs tomes (budget) n'a pas de page à sa référence. L'AN sert un
    texte par sa référence ; le Sénat par session et numéro, la session
    courant d'octobre à septembre.
    """
    decoupe = _ref_document(ref)
    if decoupe is None:
        return ""
    type_document, chambre, nature, numero = decoupe
    page = "tas" if nature == "BTA" else _PAGE_SENAT_PAR_TYPE.get(type_document)
    if page is None:
        return ""
    if chambre == "AN":
        return f"https://www.assemblee-nationale.fr/dyn/opendata/{ref}.html"
    session = (jour.year if jour.month >= 10 else jour.year - 1) % 100
    return f"https://www.senat.fr/leg/{page}{session:02d}-{numero:03d}.html"


def libelle_document(ref):
    """Nom court du texte `ref` (« Texte adopté n° 266 »), ou "" si la référence est illisible."""
    decoupe = _ref_document(ref)
    if decoupe is None:
        return ""
    _, _, nature, numero = decoupe
    if nature == "BTA":
        nom = "Texte adopté"
    elif nature == "BTC":
        nom = "Texte de la commission"
    else:
        nom = "Texte"
    return f"{nom} n° {numero}"


def url_photo_depute(uid, legislature=LEGISLATURE):
    """Adresse de la photo officielle du député `uid` (« PA… ») pour `legislature`."""
    return _URL_PHOTO_DEPUTE.format(legislature=legislature, numero=uid.removeprefix("PA"))


def iter_acteurs_toutes_legislatures():
    """
    Acteurs de l'archive historique, députés de toutes législatures mais
    aussi sénateurs et ministres : à l'appelant de filtrer par législature.
    """
    for contenu in _telecharger_zip_json(URL_ACTEURS_MANDATS_ORGANES_HISTORIQUE, "json/acteur/"):
        yield contenu["acteur"]


def iter_organes_toutes_legislatures():
    """Organes de l'archive historique (groupes : `codeType == "GP"`)."""
    for contenu in _telecharger_zip_json(URL_ACTEURS_MANDATS_ORGANES_HISTORIQUE, "json/organe/"):
        yield contenu["organe"]


def iter_scrutins(legislature=LEGISLATURE):
    """Scrutins de la `legislature`."""
    if legislature in _ARCHIVES_MONOFICHIER:
        data = _telecharger_json_monofichier(_url_scrutins(legislature))
        yield from comme_liste(data["scrutins"]["scrutin"])
        return
    for contenu in _telecharger_zip_json(_url_scrutins(legislature), "json/"):
        yield contenu["scrutin"]


def iter_dossiers_legislatifs(legislature=LEGISLATURE):
    """Dossiers de l'archive de la `legislature` (voir URL_DOSSIERS_LEGISLATIFS)."""
    if legislature in _ARCHIVES_MONOFICHIER:
        data = _telecharger_json_monofichier(_url_dossiers_legislatifs(legislature))
        for item in comme_liste(data["export"]["dossiersLegislatifs"]["dossier"]):
            yield item["dossierParlementaire"]
        return
    for contenu in _telecharger_zip_json(
        _url_dossiers_legislatifs(legislature), "json/dossierParlementaire/"
    ):
        yield contenu["dossierParlementaire"]


class ArchiveTronquee(requests.RequestException):
    """
    Téléchargement plus court que le Content-Length annoncé, sans erreur
    HTTP. Hérite de RequestException pour être retenté comme une erreur réseau.
    """


def _session_amendements():
    session = requests.Session()
    retry = Retry(
        total=5,
        connect=5,
        read=5,
        backoff_factor=0.5,
        # 429 retenté comme une erreur transitoire, en respectant Retry-After.
        status_forcelist=[429, 500, 502, 503, 504],
    )
    session.mount("https://", requests.adapters.HTTPAdapter(max_retries=retry))
    return session


def iter_amendements(legislature=LEGISLATURE):
    """
    `(dossier_ref, amendement)` pour chaque amendement de la `legislature` ;
    `dossier_ref` vient du chemin dans le zip.

    L'archive est téléchargée en entier vers un fichier temporaire : le
    rapprochement par séance a besoin de tous les amendements, et les
    requêtes Range ciblées échouaient souvent sur cette source.
    """
    reponse = _session_amendements().get(
        _url_amendements(legislature), stream=True, timeout=TIMEOUT_SECONDES
    )
    with reponse, tempfile.TemporaryFile() as fichier_zip:
        reponse.raise_for_status()
        for bloc in reponse.iter_content(chunk_size=1024 * 1024):
            fichier_zip.write(bloc)
        attendu = reponse.headers.get("Content-Length")
        if attendu and fichier_zip.tell() != int(attendu):
            raise ArchiveTronquee(
                f"{_url_amendements(legislature)} : {fichier_zip.tell()} octets reçus "
                f"sur {attendu} annoncés"
            )
        fichier_zip.seek(0)
        with zipfile.ZipFile(fichier_zip) as archive:
            for nom in archive.namelist():
                if not nom.startswith("json/") or not nom.endswith(".json"):
                    continue
                with archive.open(nom) as fichier:
                    contenu = json.load(fichier)
                yield nom.split("/")[1], contenu["amendement"]
