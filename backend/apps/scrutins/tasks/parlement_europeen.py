"""Scrutins du Parlement européen : titres lisibles, rattachement aux procédures (Loi), synthèses."""
import re
from datetime import date, timedelta

from celery import shared_task

from config.taches import DUREE_IMPORT_HISTORIQUE
from integrations import oeil
from integrations import parlement_europeen as pe

from ..models import SUFFIXE_VOTE_FINAL_UE, Loi, Scrutin

from .commun import ERREURS_RESEAU, logger


# Seul le vote nominatif électronique a une liste de votants.
METHODE_VOTE_NOMINATIF_PE = "def/ep-decision-methods/VOTE_ELECTRONIC_ROLLCALL"

# Issues d'un vote dans le vocabulaire de la source ; autre valeur : résultat vide.
RESULTAT_PAR_STATUT_PE = {
    "def/ep-statuses/ADOPTED": Scrutin.RESULTAT_ADOPTE,
    "def/ep-statuses/REJECTED": Scrutin.RESULTAT_REJETE,
}


def _libelle_decision_pe(decision):
    """Libellé d'une décision : français, sinon multilingue, anglais, puis le premier disponible."""
    libelles = decision.get("activity_label") or {}
    for cle in ("fr", "mul", "en"):
        if libelles.get(cle):
            return libelles[cle]
    return next(iter(libelles.values()), "")


# Classement d'une partie du titre brut d'un vote (« A10-0272/2025 - Tomislav
# Sokol - Après le considérant 22 - Am 247 »), référence et rapporteur retirés,
# d'après le début de la partie, sans casse.
_DEBUTS_PARTIE_AMENDEMENT_PE = (
    "am ", "§", "considérant", "visa", "article", "annexe", "après", "avant",
    "recommandation n°", "proposition de rejet",
)
_DEBUTS_VOTE_FINAL_PE = (
    "proposition de résolution", "proposition de la commission", "proposition de décision",
    "proposition de règlement", "projet de décision", "projet de règlement",
    "projet de recommandation", "projet du conseil", "projet commun", "accord provisoire",
    "procédure d'approbation", "élection de la commission",
)
_DEBUTS_PROCEDURE_PE = (
    "ordre du jour", "demande", "décision d'engager", "décision du maintien",
    "prolongation du mandat",
)
# Vote sur le calendrier des périodes de session ("11-12 novembre").
_RE_CALENDRIER_PE = re.compile(r"\d{1,2}(-\d{1,2})? \w+")
CATEGORIE_PE_PROCEDURE = "PROCEDURE"
CATEGORIE_PE_AMENDEMENT = "AMENDEMENT"
CATEGORIE_PE_VOTE_FINAL = "VOTE_FINAL"
CATEGORIE_PE_AUTRE = "AUTRE"
# Début de la partie de tout vote final : le suffixe du titre est ce qui le
# désigne comme vote sur l'ensemble (`Q_VOTE_ENSEMBLE`).
PARTIE_VOTE_FINAL_PE = SUFFIXE_VOTE_FINAL_UE.removeprefix(" — ")


def _commence_par(texte, debuts):
    texte = texte.strip().lower()
    return any(texte.startswith(debut) for debut in debuts)


def _rang_partie(morceau):
    """Rang d'une partie de vote par division : 1 → "1re partie", 2 → "2e partie"."""
    morceau = int(morceau)
    return f"{'1re' if morceau == 1 else f'{morceau}e'} partie"


def _humaniser_partie_pe(partie):
    """
    Partie technique en français courant : « § 13/1 » → « paragraphe 13,
    1re partie », « Après le § 15 » → « après le paragraphe 15 ».
    """
    partie = re.sub(
        r"(§\s*|[Cc]onsidérant\s+)(\w+)/(\d+)",
        lambda c: f"{c.group(1)}{c.group(2)}, {_rang_partie(c.group(3))}",
        partie.strip(),
    )
    partie = re.sub(r"§\s*", "paragraphe ", partie)
    return partie[:1].lower() + partie[1:]


def _amendement_lisible_pe(partie):
    """
    « Am 247 » → « amendement 247 » ; « Am 14= 59= » → « amendements
    identiques 14, 59 » ; « Am 10/2 » → « amendement 10, 2e partie ». Les
    suffixes de la source (S, PC) sont gardés.
    """
    reste = partie.strip()[3:].strip()
    division = re.search(r"/(\d+)\s*$", reste)
    if division:
        reste = reste[: division.start()]
    numeros = [n.strip() for n in reste.split("=") if n.strip()]
    if len(numeros) > 1:
        texte = "amendements identiques " + ", ".join(numeros)
    elif numeros and re.fullmatch(r"\w+", numeros[0]):
        texte = f"amendement {numeros[0]}"
    else:
        texte = f"amendements {numeros[0] if numeros else reste}"
    if division:
        texte += f", {_rang_partie(division.group(1))}"
    return texte


def partie_votee_pe(libelle):
    """
    Décompose le titre brut d'un vote en `(categorie, partie, reference)` :
    la catégorie (procédure, amendement, vote final, autre), ce qui est voté
    en français courant, et la référence du document. Fonction pure.
    """
    libelle = (libelle or "").strip()
    correspondance = pe.RE_DOCUMENT.match(libelle)
    if not correspondance:
        if _commence_par(libelle, _DEBUTS_PROCEDURE_PE) or _RE_CALENDRIER_PE.fullmatch(libelle):
            return CATEGORIE_PE_PROCEDURE, libelle, None
        parties = [p.strip() for p in libelle.split(" - ") if p.strip()]
        if len(parties) > 1 and parties[-1].lower().startswith("am "):
            # Amendement sans document de séance (budget annuel) : la première
            # partie nomme le texte, déjà dans l'intitulé.
            emplacement = ", ".join(_humaniser_partie_pe(p) for p in parties[1:-1])
            amendement = _amendement_lisible_pe(parties[-1])
            partie = f"{amendement} ({emplacement})" if emplacement else amendement
            return CATEGORIE_PE_AMENDEMENT, partie, None
        if _commence_par(libelle, _DEBUTS_VOTE_FINAL_PE):
            return CATEGORIE_PE_VOTE_FINAL, PARTIE_VOTE_FINAL_PE, None
        return CATEGORIE_PE_AUTRE, libelle, None

    reference = correspondance.group(0)
    reste = libelle[correspondance.end():].lstrip(" -–")
    parties = [p.strip() for p in re.split(r" - ", reste) if p.strip()]
    # Les parties avant la première reconnue sont les rapporteurs.
    debuts_reconnus = _DEBUTS_PARTIE_AMENDEMENT_PE + _DEBUTS_VOTE_FINAL_PE + _DEBUTS_PROCEDURE_PE
    debut = next(
        (i for i, p in enumerate(parties) if _commence_par(p, debuts_reconnus)), None
    )
    if debut is None:
        return CATEGORIE_PE_AUTRE, " - ".join(parties) or libelle, reference
    parties = parties[debut:]
    if _commence_par(parties[0], _DEBUTS_PROCEDURE_PE):
        # Vote de procédure sur un texte connu (urgence, mandat de négociation).
        return CATEGORIE_PE_AUTRE, ", ".join(_humaniser_partie_pe(p) for p in parties), reference
    if _commence_par(parties[-1], _DEBUTS_VOTE_FINAL_PE):
        return CATEGORIE_PE_VOTE_FINAL, PARTIE_VOTE_FINAL_PE, reference
    if parties[-1].lower().startswith("am "):
        if len(parties) == 2 and _commence_par(parties[0], ("accord provisoire",)):
            # L'accord trouvé avec le Conseil est déposé comme un amendement
            # unique : l'adopter adopte le texte.
            return (
                CATEGORIE_PE_VOTE_FINAL,
                f"{PARTIE_VOTE_FINAL_PE} sur l'accord provisoire",
                reference,
            )
        amendement = _amendement_lisible_pe(parties[-1])
        emplacement = ", ".join(_humaniser_partie_pe(p) for p in parties[:-1])
        partie = f"{amendement} ({emplacement})" if emplacement else amendement
    else:
        partie = ", ".join(_humaniser_partie_pe(p) for p in parties)
    return CATEGORIE_PE_AMENDEMENT, partie, reference


def titre_scrutin_pe(libelle, contexte):
    """
    Titre lisible « <intitulé du texte> — <partie votée> », en précisant le
    document voté quand le point en regroupe plusieurs. Libellé brut inchangé
    pour un vote de procédure ou sans intitulé connu. Fonction pure.
    """
    categorie, partie, reference = partie_votee_pe(libelle)
    titre_texte = (contexte or {}).get("titre") or ""
    if categorie == CATEGORIE_PE_PROCEDURE or not titre_texte:
        titre = libelle
    else:
        precision = ""
        if reference and len(contexte.get("documents") or []) > 1:
            if reference.startswith("RC-"):
                precision = " (proposition de résolution commune)"
            else:
                precision = f" (proposition {reference})"
        suite = f" — {partie}{precision}"
        titre = titre_texte[: 500 - len(suite)] + suite
    return titre if len(titre) <= 500 else titre[:499] + "…"


def loi_depuis_procedure_pe(procedure, titre):
    """
    `(identifiant_source, defaults)` de la Loi d'une procédure
    (« 2025/0102(COD) ») : une Loi par procédure, législative ou non, titrée
    par l'intitulé de l'ordre du jour, plus parlant que l'officiel. Fonction
    pure.
    """
    return procedure, {
        "titre": (titre or procedure)[:500],
        "chambre": "UE",
        "url_source": (
            "https://oeil.secure.europarl.europa.eu/oeil/fr/procedure-file?reference="
            f"{procedure}"
        ),
    }


# Amendement au budget annuel, sans document de séance : seul l'exercice
# permet de retrouver sa procédure.
_RE_AMENDEMENT_BUDGET_PE = re.compile(
    r"^Projet de budget général de l.Union européenne pour l.exercice\s(\d{4})\b"
)
# Intitulé de la Loi du budget annuel, dont la typographie varie selon les années.
_RE_LOI_BUDGET_PE = re.compile(
    r"^Budget général de l.Union européenne pour l.exercice\s(\d{4})\b"
)


def exercice_amendement_budget_pe(libelle):
    """Exercice d'un amendement au budget annuel sans document de séance, None sinon."""
    correspondance = _RE_AMENDEMENT_BUDGET_PE.match(libelle or "")
    return int(correspondance.group(1)) if correspondance else None


class _ResolveurLoisPE:
    """
    Retrouve ou crée la Loi d'un scrutin pendant un import, en gardant chaque
    résolution : procédure citée par l'item de vote, sinon celle du document
    voté (une seule fois par document) ; un amendement au budget annuel va à
    la Loi du budget de son exercice si elle existe. Préchargé avec les
    rattachements déjà en base, pour n'interroger l'API que sur les
    documents nouveaux.
    """

    def __init__(self):
        self.loi_par_procedure = dict(
            Loi.objects.filter(chambre="UE").values_list("identifiant_source", "id")
        )
        self.procedure_par_document = {}
        deja_rattaches = Scrutin.objects.filter(chambre="UE", loi__isnull=False).values_list(
            "description", "loi__identifiant_source"
        )
        for description, procedure in deja_rattaches:
            correspondance = pe.RE_DOCUMENT.match(description or "")
            if correspondance:
                self.procedure_par_document.setdefault(correspondance.group(0), procedure)
        self.loi_budget_par_exercice = {}
        lois_budget = Loi.objects.filter(
            chambre="UE", identifiant_source__endswith="(BUD)"
        ).values_list("titre", "id")
        for titre, loi_id in lois_budget:
            correspondance = _RE_LOI_BUDGET_PE.match(" ".join(titre.split()))
            if correspondance:
                self.loi_budget_par_exercice[int(correspondance.group(1))] = loi_id

    def loi_id(self, contexte, reference, libelle=""):
        procedure = contexte.get("procedure")
        if not procedure and reference:
            if reference not in self.procedure_par_document:
                self.procedure_par_document[reference] = pe.procedure_du_document(reference)
            procedure = self.procedure_par_document[reference]
        if not procedure and not reference:
            exercice = exercice_amendement_budget_pe(libelle)
            if exercice is not None:
                return self.loi_budget_par_exercice.get(exercice)
        if not procedure:
            return None
        if procedure not in self.loi_par_procedure:
            identifiant_source, defaults = loi_depuis_procedure_pe(procedure, contexte.get("titre"))
            loi, _ = Loi.objects.get_or_create(
                identifiant_source=identifiant_source, defaults=defaults
            )
            self.loi_par_procedure[procedure] = loi.id
        return self.loi_par_procedure[procedure]


def scrutin_depuis_decision_pe(decision, contexte=None):
    """
    `(identifiant_source, defaults)` d'un scrutin du Parlement européen,
    identifié « UE-<id de la décision> », ou None si ce n'est pas un vote
    nominatif ou si l'objet n'est pas de type « Vote » (une « Decision »
    marque le sort d'un paragraphe, sans votants ni date). `contexte` donne
    l'intitulé du texte pour le titre lisible. `url_source` : résultats
    nominatifs de la séance, faute de page publique par vote. Fonction pure.
    """
    if decision.get("type") != "Vote":
        return None
    if decision.get("decision_method") != METHODE_VOTE_NOMINATIF_PE:
        return None
    identifiant_source = f"UE-{decision['activity_id']}"
    libelle = _libelle_decision_pe(decision)
    date_scrutin = decision["activity_start_date"][:10]
    defaults = {
        # Le libellé brut reste dans `description` : référence officielle, et
        # clé de rattachement de _ResolveurLoisPE.
        "titre": titre_scrutin_pe(libelle, contexte),
        "description": libelle,
        "chambre": "UE",
        "date_scrutin": date_scrutin,
        "resultat": RESULTAT_PAR_STATUT_PE.get(decision.get("decision_outcome"), ""),
        "url_source": pe.url_votes_nominaux(date_scrutin),
    }
    return identifiant_source, defaults


# Journal de progression toutes les N séances : avec la limitation de débit
# de l'API, un import lent et un import bloqué se ressemblent sinon.
LOG_PROGRESSION_TOUTES_LES_SEANCES_PE = 5


def _importer_scrutins_pe(seances):
    """
    Upsert d'un scrutin par vote nominatif des `seances`, avec titre lisible
    et Loi. Renvoie (créés, mis à jour, ignorés).
    """
    crees = mis_a_jour = ignores = 0
    resolveur = _ResolveurLoisPE()
    for index, seance in enumerate(seances, start=1):
        sitting_id = seance["activity_id"]
        for item in pe.iter_items_vote(sitting_id):
            contexte = pe.contexte_item_vote(item)
            for decision_ref in item.get("consists_of") or []:
                decision_id = decision_ref.rsplit("/", maxsplit=1)[-1]
                decision = pe.decision_vote(decision_id)
                if decision is None:
                    ignores += 1
                    continue
                resultat = scrutin_depuis_decision_pe(decision, contexte)
                if resultat is None:
                    ignores += 1
                    continue
                identifiant_source, defaults = resultat
                _, _, reference = partie_votee_pe(defaults["description"])
                defaults["loi_id"] = resolveur.loi_id(
                    contexte, reference, defaults["description"]
                )
                _, cree = Scrutin.objects.update_or_create(
                    identifiant_source=identifiant_source, defaults=defaults
                )
                crees += cree
                mis_a_jour += not cree
        if index % LOG_PROGRESSION_TOUTES_LES_SEANCES_PE == 0:
            logger.info(
                "_importer_scrutins_pe: %s séances traitées (%s créés, %s mis à jour, "
                "%s ignorés jusqu'ici)",
                index,
                crees,
                mis_a_jour,
                ignores,
            )
    return crees, mis_a_jour, ignores


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_scrutins_depuis_parlement_europeen(self):
    """
    Importe les scrutins nominatifs récents du Parlement européen (fenêtre
    glissante pe.FENETRE_GLISSANTE_JOURS), avec leur Loi et un titre lisible.

    Déclenchement : Celery Beat, chaque jour, avant l'import des votes PE ;
    ou manuel.

    Effets de bord : requêtes à l'API du Parlement (séances, items de vote,
    décisions, procédure des documents nouveaux), sous sa limite de débit ;
    upsert de Scrutin, création des Loi de procédures nouvelles. Aucune
    suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        depuis = max(
            pe.DEBUT_10E_MANDATURE, date.today() - timedelta(days=pe.FENETRE_GLISSANTE_JOURS)
        )
        crees, mis_a_jour, ignores = _importer_scrutins_pe(pe.iter_seances_depuis(depuis))
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_scrutins_depuis_parlement_europeen: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_scrutins_depuis_parlement_europeen: %s scrutins créés, %s mis à jour, "
        "%s ignorés (vote non nominatif)",
        crees,
        mis_a_jour,
        ignores,
    )
    return {"status": "ok", "crees": crees, "mis_a_jour": mis_a_jour, "ignores": ignores}


@shared_task(bind=True, max_retries=3, default_retry_delay=300, **DUREE_IMPORT_HISTORIQUE)
def importer_scrutins_historique_parlement_europeen(self, annee_depart=None):
    """
    Même import sur toute la mandature (pe.DEBUT_10E_MANDATURE), ou depuis
    le 1er janvier de `annee_depart` pour reprendre après une interruption.

    Déclenchement : manuel uniquement ; relançable sans risque de doublon.

    Effets de bord : ceux de l'import quotidien, sur toute la période :
    beaucoup de requêtes limitées en débit, donc long.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        depuis = pe.DEBUT_10E_MANDATURE
        if annee_depart:
            depuis = max(depuis, date(annee_depart, 1, 1))
        crees, mis_a_jour, ignores = _importer_scrutins_pe(pe.iter_seances_depuis(depuis))
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_scrutins_historique_parlement_europeen: erreur réseau, nouvelle "
            "tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_scrutins_historique_parlement_europeen: %s scrutins créés, %s mis à jour, "
        "%s ignorés (vote non nominatif)",
        crees,
        mis_a_jour,
        ignores,
    )
    return {"status": "ok", "crees": crees, "mis_a_jour": mis_a_jour, "ignores": ignores}


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def enrichir_scrutins_parlement_europeen(self, annee_depart=None):
    """
    Donne titre lisible et Loi aux scrutins PE déjà en base, sans redemander
    chaque décision : le libellé brut est déjà stocké. Idempotent ; un
    scrutin absent de la base est ignoré.

    Déclenchement : manuel uniquement (`annee_depart` pour reprendre) ;
    l'import quotidien enrichit déjà les nouveaux scrutins.

    Effets de bord : requêtes à l'API (séances, items de vote, procédure des
    documents), donc long ; mise à jour en masse de Scrutin (titre,
    description, loi), création des Loi manquantes. Aucune suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement,
    sans perte : chaque séance est enregistrée avant la suivante.
    """
    depuis = pe.DEBUT_10E_MANDATURE
    if annee_depart:
        depuis = max(depuis, date(annee_depart, 1, 1))
    scrutins = {
        s.identifiant_source: s
        for s in Scrutin.objects.filter(chambre="UE").only(
            "id", "identifiant_source", "titre", "description", "loi_id"
        )
    }
    resolveur = _ResolveurLoisPE()
    enrichis = inchanges = absents = 0
    try:
        for index, seance in enumerate(pe.iter_seances_depuis(depuis), start=1):
            a_mettre_a_jour = []
            for item in pe.iter_items_vote(seance["activity_id"]):
                contexte = pe.contexte_item_vote(item)
                for decision_ref in item.get("consists_of") or []:
                    identifiant = "UE-" + decision_ref.rsplit("/", maxsplit=1)[-1]
                    scrutin = scrutins.get(identifiant)
                    if scrutin is None:
                        absents += 1
                        continue
                    libelle = scrutin.description or scrutin.titre
                    _, _, reference = partie_votee_pe(libelle)
                    valeurs = (
                        titre_scrutin_pe(libelle, contexte),
                        libelle,
                        resolveur.loi_id(contexte, reference, libelle),
                    )
                    if valeurs == (scrutin.titre, scrutin.description, scrutin.loi_id):
                        inchanges += 1
                        continue
                    scrutin.titre, scrutin.description, scrutin.loi_id = valeurs
                    a_mettre_a_jour.append(scrutin)
            Scrutin.objects.bulk_update(a_mettre_a_jour, ["titre", "description", "loi"])
            enrichis += len(a_mettre_a_jour)
            if index % LOG_PROGRESSION_TOUTES_LES_SEANCES_PE == 0:
                logger.info(
                    "enrichir_scrutins_parlement_europeen: %s séances traitées (%s scrutins "
                    "enrichis jusqu'ici)",
                    index,
                    enrichis,
                )
    except ERREURS_RESEAU as exc:
        logger.warning(
            "enrichir_scrutins_parlement_europeen: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "enrichir_scrutins_parlement_europeen: %s scrutins enrichis, %s inchangés, %s "
        "décisions absentes de la base",
        enrichis,
        inchanges,
        absents,
    )
    return {
        "status": "ok",
        "enrichis": enrichis,
        "inchanges": inchanges,
        "absents": absents,
        "lois_ue": Loi.objects.filter(chambre="UE").count(),
    }


# Le PE publie la synthèse d'un texte adopté une à quatre semaines après le
# vote : au-delà de cette fenêtre, une loi sans synthèse n'en aura pas
# (budget, acte délégué...) et n'est plus redemandée chaque jour.
FENETRE_SYNTHESES_PE_JOURS = 90


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_syntheses_parlement_europeen(self, toutes=False):
    """
    Récupère la synthèse officielle du texte adopté (Observatoire législatif)
    des lois PE qui n'en ont pas encore : celles votées dans les
    FENETRE_SYNTHESES_PE_JOURS derniers jours, ou toutes si `toutes`.

    Déclenchement : Celery Beat, chaque jour après l'import des scrutins PE ;
    manuel avec `toutes=True` pour l'historique.

    Effets de bord : deux requêtes à l'Observatoire législatif par loi (fiche
    de procédure, puis synthèse) ; mise à jour de Loi.synthese, jamais
    remplacée une fois posée. Aucune suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement,
    sans perte : chaque synthèse est enregistrée dès qu'elle est lue.
    """
    lois = Loi.objects.filter(chambre="UE", synthese="")
    if not toutes:
        depuis = date.today() - timedelta(days=FENETRE_SYNTHESES_PE_JOURS)
        lois = lois.filter(scrutins__date_scrutin__gte=depuis).distinct()
    trouvees = absentes = 0
    try:
        for loi in lois.only("id", "identifiant_source").order_by("id"):
            synthese = oeil.synthese_texte_adopte(loi.identifiant_source)
            if synthese:
                Loi.objects.filter(pk=loi.pk).update(synthese=synthese)
                trouvees += 1
            else:
                absentes += 1
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_syntheses_parlement_europeen: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_syntheses_parlement_europeen: %s synthèses enregistrées, %s lois sans "
        "synthèse publiée",
        trouvees,
        absentes,
    )
    return {"status": "ok", "trouvees": trouvees, "absentes": absentes}
