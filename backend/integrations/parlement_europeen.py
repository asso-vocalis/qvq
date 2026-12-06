"""
API open data du Parlement européen (data.europarl.europa.eu/api/v2), pour
les imports de apps.elus, apps.partis, apps.scrutins et apps.votes.

API REST JSON-LD : une requête par ressource, listes paginées par
`offset`/`limit`. Périmètre : élus français de la mandature en cours.
"""

import re
from datetime import date

import requests
from urllib3.util import Retry

URL_API_BASE = "https://data.europarl.europa.eu/api/v2"

# Mandature en cours, que l'API n'expose pas : libellé de la fiche élu.
MANDATURE = "10"

# Borne basse de l'import des séances : l'API ne connaît que des dates.
DEBUT_10E_MANDATURE = date(2024, 7, 16)

# Jours revisités par les imports quotidiens : bien au-delà du délai de
# publication, une séance plus ancienne est stable. L'historique complet
# passe par les tâches manuelles importer_*_historique_parlement_europeen.
FENETRE_GLISSANTE_JOURS = 10

LIMITE_PAGINATION = 100

TIMEOUT_SECONDES = 30

_FORMAT_JSON_LD = "application/ld+json"

# Procès-verbal « Résultat des votes par appel nominal » d'une séance, avec les
# votants de tout l'hémicycle : seule page publique qui permet de vérifier un
# vote. Ses ancres par vote (`titlediv<n°>`) ne déplient pas le vote visé,
# d'où un lien vers la séance.
URL_VOTES_NOMINAUX = (
    "https://www.europarl.europa.eu/doceo/document/PV-{mandature}-{date}-RCV_FR.html"
)


def url_votes_nominaux(date_seance):
    """URL des résultats des votes par appel nominal de la séance du `date_seance` (AAAA-MM-JJ)."""
    return URL_VOTES_NOMINAUX.format(mandature=MANDATURE, date=date_seance)


def _session():
    """
    Session qui attend le Retry-After des 429 : le débit réel est bien plus
    bas que celui documenté, et le retry Celery, à délai fixe, ferait
    échouer les imports en boucle.
    """
    session = requests.Session()
    retry = Retry(
        total=10,
        status_forcelist=[429, 500, 502, 503, 504],
        respect_retry_after_header=True,
        # Pour les 5xx sans Retry-After ; un 429 attend le délai imposé.
        backoff_factor=1,
    )
    session.mount("https://", requests.adapters.HTTPAdapter(max_retries=retry))
    return session


_SESSION = _session()


def _get(chemin, **params):
    """
    Corps JSON de `URL_API_BASE + chemin`.

    Un 204 (liste vide, documenté) devient {"data": []}. Un 200 qui relaie
    une erreur du back-office (`error` sans `data`) lève HTTPError, pour être
    retenté comme une erreur réseau.
    """
    reponse = _SESSION.get(
        f"{URL_API_BASE}{chemin}",
        params={"format": _FORMAT_JSON_LD, **params},
        timeout=TIMEOUT_SECONDES,
    )
    reponse.raise_for_status()
    if reponse.status_code == 204:
        return {"data": []}
    corps = reponse.json()
    if "data" not in corps and "error" in corps:
        raise requests.HTTPError(
            f"Erreur relayée par l'API sous un statut {reponse.status_code} : {corps['error']}",
            response=reponse,
        )
    return corps


def _get_ressource_unique(chemin, **params):
    """Unique élément de "data" d'un endpoint de détail."""
    return _get(chemin, **params)["data"][0]


def _iter_pages(chemin, **params):
    """
    Éléments d'un endpoint de liste, page après page. S'arrête sur une page
    incomplète : `x-total-count` ne fait que recopier `limit`.
    """
    offset = 0
    while True:
        page = _get(chemin, offset=offset, limit=LIMITE_PAGINATION, **params)["data"]
        yield from page
        if len(page) < LIMITE_PAGINATION:
            return
        offset += LIMITE_PAGINATION


def iter_meps_actuels_fr():
    """Eurodéputés français en mandat (résumé ; détail par mep_detail())."""
    yield from _iter_pages("/meps/show-current", **{"country-of-representation": "FR"})


def mep_detail(identifiant):
    """
    Détail d'un eurodéputé : `hasMembership[]`, avec
    `membershipClassification`, `organization`, `role` et
    `memberDuring.{startDate,endDate}` (pas d'endDate : en cours).
    """
    return _get_ressource_unique(f"/meps/{identifiant}")


def corporate_body(organisation_id):
    """
    Détail d'une organisation (`organisation_id` sans « org/ ») : `label`,
    `altLabel` par langue, `isVersionOf` (version canonique, parfois absente).
    """
    return _get_ressource_unique(f"/corporate-bodies/{organisation_id}")


def iter_seances(annee):
    """Séances plénières de `annee` ; leurs items de vote sont dans `consists_of[]`."""
    yield from _iter_pages("/meetings", year=annee)


def iter_seances_depuis(depuis):
    """Séances depuis la date `depuis`, l'API ne paginant que par année."""
    depuis_iso = depuis.isoformat()
    for annee in range(depuis.year, date.today().year + 1):
        for seance in iter_seances(annee):
            if seance.get("activity_date", "") < depuis_iso:
                continue
            yield seance


def iter_items_vote(sitting_id):
    """Items de vote d'une séance ; chacun référence une ou plusieurs décisions."""
    yield from _iter_pages(f"/meetings/{sitting_id}/vote-results")


def decision_vote(decision_id):
    """
    Détail d'une décision de vote : `decision_method` (nominatif :
    VOTE_ELECTRONIC_ROLLCALL), `decision_outcome`,
    `had_voter_favor/against/abstention`, `activity_label`.

    None sur un 404 : un item peut référencer une décision introuvable, et
    un retry Celery relancerait tout l'import pour une seule décision.
    """
    try:
        return _get_ressource_unique(f"/events/{decision_id}")
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return None
        raise


# Référence de procédure (« 2025/0102(COD) »). Suffixe R ou M : sous-procédure
# à fiche propre (rapport intérimaire, résolution accompagnant une approbation),
# sans laquelle ses votes resteraient sans Loi.
RE_PROCEDURE = re.compile(r"\b\d{4}/\d{4}[RM]?\([A-Z]+\)")

# Document de séance (« A10-0272/2025 », « RC-B10-0394/2026 ») : rapport (A),
# résolution (B), résolution commune (RC-B), Conseil (C). Un vote peut porter
# sur un document d'une mandature antérieure.
RE_DOCUMENT = re.compile(r"\b(?:RC-)?[ABC]\d{1,2}-\d{4}/\d{4}")

# Renvoi de lecture (« ***I ») en fin de titre, sans intérêt pour un citoyen.
_RE_ETOILES = re.compile(r"\s*\*+[IV]*\s*$")


def _texte_localise(valeur):
    """Version française d'un champ multilingue (dict par langue), sinon anglaise."""
    if isinstance(valeur, dict):
        return valeur.get("fr") or valeur.get("mul") or valeur.get("en") or ""
    return valeur or ""


def contexte_item_vote(item):
    """
    Ce qu'un item de vote dit du texte voté, sans accès réseau : `titre`
    (sans renvoi « *** »), `documents` (dans l'ordre du `structuredLabel`) et
    `procedure`, quand l'étiquette la cite (sinon voir procedure_du_document).
    """
    titre = _RE_ETOILES.sub("", _texte_localise(item.get("activity_label")).strip())
    etiquette = _texte_localise(item.get("structuredLabel"))
    documents = list(dict.fromkeys(RE_DOCUMENT.findall(etiquette)))
    procedure = RE_PROCEDURE.search(etiquette)
    return {
        "titre": titre,
        "documents": documents,
        "procedure": procedure.group(0) if procedure else None,
    }


def identifiant_document(reference):
    """
    Identifiant API d'un document : « A10-0272/2025 » -> « A-10-2025-0272 »,
    « RC-B10-0394/2026 » -> « RC-10-2026-0394 ». None pour un document du
    Conseil, absent de l'API.
    """
    correspondance = re.fullmatch(r"(RC-)?([ABC])(\d{1,2})-(\d{4})/(\d{4})", reference)
    if not correspondance:
        return None
    commun, lettre, mandature, numero, annee = correspondance.groups()
    if commun:
        return f"RC-{mandature}-{annee}-{numero}"
    if lettre == "C":
        return None
    return f"{lettre}-{mandature}-{annee}-{numero}"


def procedure_du_document(reference):
    """
    Procédure (« 2025/0102(COD) ») du document `reference`, ou None. Deux
    requêtes : le document, puis la procédure pour son `label` typé.
    """
    identifiant = identifiant_document(reference)
    if identifiant is None:
        return None
    try:
        document = _get_ressource_unique(f"/plenary-documents/{identifiant}")
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return None
        raise
    procedures = [
        ref for ref in document.get("inverse_created_a_realization_of") or []
        if ref.startswith("eli/dl/proc/")
    ]
    if not procedures:
        return None
    try:
        procedure = _get_ressource_unique(f"/procedures/{procedures[0].rsplit('/', 1)[-1]}")
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return None
        raise
    label = procedure.get("label") or ""
    return label if RE_PROCEDURE.fullmatch(label) else None
