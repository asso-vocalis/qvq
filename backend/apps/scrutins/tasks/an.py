"""Scrutins de l'Assemblée nationale et leur rattachement aux dossiers législatifs (Loi)."""
from celery import shared_task

from config.taches import DUREE_IMPORT_HISTORIQUE
from integrations import assemblee_nationale as an

from ..models import Loi, Scrutin

from .commun import ERREURS_RESEAU, logger

# Seules valeurs de `sort.code` dans la source ; toute autre laisse le résultat vide.
RESULTAT_PAR_CODE_SORT = {
    "adopté": Scrutin.RESULTAT_ADOPTE,
    "rejeté": Scrutin.RESULTAT_REJETE,
}

# Type d'après le code, pas le libellé : la source libelle certaines motions
# de censure « scrutin public solennel ». Code inconnu : type vide.
TYPE_PAR_CODE_AN = {
    "SPO": Scrutin.TYPE_ORDINAIRE,
    "SPS": Scrutin.TYPE_SOLENNEL,
    "SAT": Scrutin.TYPE_TRIBUNE,
    "MOC": Scrutin.TYPE_MOTION_CENSURE,
    "SSG": Scrutin.TYPE_CONGRES,
}


def loi_depuis_scrutin(scrutin):
    """
    `(identifiant_source, defaults)` de la Loi du `scrutin`
    (`objet.dossierLegislatif`), ou None si la source ne le rattache à aucun
    dossier, ce qui arrive souvent (motions, procédure, amendements).
    Fonction pure.
    """
    dossier = (scrutin.get("objet") or {}).get("dossierLegislatif")
    if not dossier or not dossier.get("dossierRef"):
        return None
    identifiant_source = an.texte(dossier["dossierRef"])
    legislature = an.texte(scrutin["legislature"])
    defaults = {
        "titre": dossier.get("libelle") or identifiant_source,
        "chambre": "AN",
        "url_source": f"https://www.assemblee-nationale.fr/dyn/{legislature}/dossiers/{identifiant_source}",
    }
    return identifiant_source, defaults


def scrutins_lies_a_dossier(dossier):
    """
    Identifiants des scrutins que référencent les actes de décision d'un
    dossier (`voteRef`). C'est le lien inverse de `objet.dossierLegislatif` :
    il ne porte que sur les votes de décision, mais existe aussi pour les
    législatures où le lien direct manque. Fonction pure.
    """
    identifiants = set()

    def parcourir(actes):
        for acte in an.comme_liste(actes):
            identifiants.update(_scrutins_references_par_acte(acte))
            parcourir((acte.get("actesLegislatifs") or {}).get("acteLegislatif"))

    parcourir((dossier.get("actesLegislatifs") or {}).get("acteLegislatif"))
    return identifiants


def _scrutins_references_par_acte(acte):
    """Scrutins référencés par un acte (`voteRef`, `voteRefs.voteRef`), sans ses sous-actes."""
    references = an.comme_liste(acte.get("voteRef"))
    vote_refs = acte.get("voteRefs")
    if isinstance(vote_refs, dict):
        references = references + an.comme_liste(vote_refs.get("voteRef"))
    return {an.texte(item) for item in references if an.texte(item)}


def an_loi_depuis_dossier(dossier):
    """
    `(identifiant_source, defaults)` de la Loi d'un dossier AN découvert par
    ses actes plutôt que par un scrutin. Fonction pure.
    """
    identifiant_source = an.texte(dossier["uid"])
    legislature = an.texte(dossier["legislature"])
    # Loi.titre est limité à 500 caractères ; quelques titres officiels dépassent.
    titre = (dossier.get("titreDossier") or {}).get("titre") or identifiant_source
    defaults = {
        "titre": titre if len(titre) <= 500 else titre[:499] + "…",
        "chambre": "AN",
        "url_source": f"https://www.assemblee-nationale.fr/dyn/{legislature}/dossiers/{identifiant_source}",
        "nature": an_nature_depuis_dossier(dossier),
    }
    return identifiant_source, defaults


def an_nature_depuis_dossier(dossier):
    """Libellé de la procédure d'un dossier AN (Loi.nature), "" si absent. Fonction pure."""
    return (an.texte((dossier.get("procedureParlementaire") or {}).get("libelle")) or "")[:100]


def scrutin_depuis_source(scrutin):
    """
    `(identifiant_source, defaults)` d'un scrutin AN, sans la Loi, résolue
    par l'appelant. Le titre est tronqué à 500 caractères : contrairement au
    Sénat, aucun autre champ ne peut garder le texte complet (`description`
    porte le demandeur du scrutin). Fonction pure.
    """
    identifiant_source = an.texte(scrutin["uid"])
    numero = an.texte(scrutin["numero"])
    legislature = an.texte(scrutin["legislature"])
    code_sort = an.texte((scrutin.get("sort") or {}).get("code"))
    titre = scrutin["titre"]
    if len(titre) > 500:
        titre = titre[:499] + "…"
    defaults = {
        "titre": titre,
        "description": (scrutin.get("demandeur") or {}).get("texte") or "",
        "chambre": "AN",
        "periode": legislature,
        "date_scrutin": scrutin["dateScrutin"],
        "resultat": RESULTAT_PAR_CODE_SORT.get(code_sort, ""),
        "type_scrutin": TYPE_PAR_CODE_AN.get(
            an.texte((scrutin.get("typeVote") or {}).get("codeTypeVote")), ""
        ),
        # URL reconstruite, la source ne la fournit pas.
        "url_source": f"https://www.assemblee-nationale.fr/dyn/{legislature}/scrutins/{numero}",
    }
    return identifiant_source, defaults


def _importer_scrutins_an(legislatures):
    """
    Upsert des scrutins et de leurs lois pour chaque législature de
    `legislatures`. Renvoie (scrutins créés, mis à jour, lois créées, mises
    à jour). Les erreurs réseau remontent à la tâche, qui décide du retry.
    """
    crees = mis_a_jour = 0
    lois_creees = lois_maj = 0
    for legislature in legislatures:
        for scrutin in an.iter_scrutins(legislature):
            loi_id = None
            resultat_loi = loi_depuis_scrutin(scrutin)
            if resultat_loi is not None:
                identifiant_loi, defaults_loi = resultat_loi
                loi, loi_creee = Loi.objects.update_or_create(
                    identifiant_source=identifiant_loi, defaults=defaults_loi
                )
                loi_id = loi.id
                lois_creees += loi_creee
                lois_maj += not loi_creee

            identifiant_source, defaults = scrutin_depuis_source(scrutin)
            defaults["loi_id"] = loi_id
            _, cree = Scrutin.objects.update_or_create(
                identifiant_source=identifiant_source, defaults=defaults
            )
            crees += cree
            mis_a_jour += not cree
    return crees, mis_a_jour, lois_creees, lois_maj


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_scrutins_depuis_source(self):
    """
    Importe les scrutins de la législature AN en cours et les lois qu'ils
    référencent.

    Déclenchement : Celery Beat, chaque nuit, avant l'import des votes ; ou
    manuel.

    Effets de bord : télécharge l'archive « scrutins » de l'AN ; upsert de
    Loi et de Scrutin sur `identifiant_source`. Aucune suppression : un
    scrutin publié ne disparaît pas de la source.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        crees, mis_a_jour, lois_creees, lois_maj = _importer_scrutins_an([an.LEGISLATURE])
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_scrutins_depuis_source: erreur réseau, nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_scrutins_depuis_source: %s scrutins créés, %s mis à jour ; "
        "%s lois créées, %s mises à jour",
        crees,
        mis_a_jour,
        lois_creees,
        lois_maj,
    )
    return {
        "status": "ok",
        "crees": crees,
        "mis_a_jour": mis_a_jour,
        "lois_creees": lois_creees,
        "lois_maj": lois_maj,
    }


@shared_task(bind=True, max_retries=3, default_retry_delay=300, **DUREE_IMPORT_HISTORIQUE)
def importer_scrutins_legislatures_anterieures(self):
    """
    Même import que importer_scrutins_depuis_source, pour les législatures
    closes (an.LEGISLATURES_ANTERIEURES).

    Déclenchement : manuel uniquement (législatures closes), avant les votes
    et les rôles de ces législatures.

    Effets de bord : télécharge l'archive « scrutins » de chaque législature ;
    upsert de Loi et de Scrutin. Aucune suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        crees, mis_a_jour, lois_creees, lois_maj = _importer_scrutins_an(an.LEGISLATURES_ANTERIEURES)
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_scrutins_legislatures_anterieures: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_scrutins_legislatures_anterieures: %s scrutins créés, %s mis à jour ; "
        "%s lois créées, %s mises à jour",
        crees,
        mis_a_jour,
        lois_creees,
        lois_maj,
    )
    return {
        "status": "ok",
        "crees": crees,
        "mis_a_jour": mis_a_jour,
        "lois_creees": lois_creees,
        "lois_maj": lois_maj,
    }


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_rattachements_scrutin_dossier_depuis_source(self):
    """
    Rattache à leur loi les scrutins de la législature en cours que la source
    ne relie pas directement, grâce au lien inverse porté par les dossiers
    (scrutins_lies_a_dossier).

    Déclenchement : Celery Beat, chaque nuit, après l'import des scrutins et
    avant celui des rôles ; ou manuel.

    Effets de bord : télécharge l'archive « dossiers législatifs » de l'AN ;
    upsert des Loi découvertes ainsi ; ne renseigne Scrutin.loi que là où
    elle manque, jamais à la place d'un rattachement direct.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        rattaches, lois = _rattacher_scrutins_via_voteref(an.iter_dossiers_legislatifs())
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_rattachements_scrutin_dossier_depuis_source: erreur réseau, nouvelle "
            "tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_rattachements_scrutin_dossier_depuis_source: %s lois upsertées, %s scrutins "
        "rattachés",
        lois,
        rattaches,
    )
    return {"status": "ok", "lois": lois, "scrutins_rattaches": rattaches}


@shared_task(bind=True, max_retries=3, default_retry_delay=300, **DUREE_IMPORT_HISTORIQUE)
def importer_rattachements_scrutin_dossier_legislatures_anterieures(self):
    """
    Même rattachement pour les législatures closes, où c'est le seul lien
    scrutin-loi disponible (leur archive n'a pas le lien direct). Les lois
    créées permettent ensuite de rattacher leurs auteurs et rapporteurs.

    Déclenchement : manuel uniquement, après l'import des scrutins de ces
    législatures.

    Effets de bord : télécharge l'archive « dossiers législatifs » de chaque
    législature ; upsert de Loi ; Scrutin.loi seulement là où elle manque.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        rattaches = lois = 0
        for legislature in an.LEGISLATURES_ANTERIEURES:
            r, l = _rattacher_scrutins_via_voteref(an.iter_dossiers_legislatifs(legislature))
            rattaches += r
            lois += l
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_rattachements_scrutin_dossier_legislatures_anterieures: erreur réseau, "
            "nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_rattachements_scrutin_dossier_legislatures_anterieures: %s lois upsertées, "
        "%s scrutins rattachés",
        lois,
        rattaches,
    )
    return {"status": "ok", "lois": lois, "scrutins_rattaches": rattaches}


def _rattacher_scrutins_via_voteref(dossiers):
    """
    Pour chaque dossier référençant des scrutins encore sans loi, upsert de
    sa Loi puis rattachement de ces scrutins (une mise à jour par dossier).
    Renvoie (scrutins rattachés, lois upsertées).
    """
    scrutins_id_par_identifiant = dict(
        Scrutin.objects.filter(chambre="AN", loi__isnull=True).values_list(
            "identifiant_source", "id"
        )
    )

    lois_par_dossier = {}
    refs_par_dossier = {}
    for dossier in dossiers:
        refs_connues = scrutins_lies_a_dossier(dossier) & scrutins_id_par_identifiant.keys()
        if not refs_connues:
            continue
        identifiant_dossier, defaults = an_loi_depuis_dossier(dossier)
        lois_par_dossier[identifiant_dossier] = defaults
        refs_par_dossier[identifiant_dossier] = refs_connues

    rattaches = 0
    for identifiant_dossier, defaults in lois_par_dossier.items():
        loi, _ = Loi.objects.update_or_create(
            identifiant_source=identifiant_dossier, defaults=defaults
        )
        scrutin_ids = [
            scrutins_id_par_identifiant[ref] for ref in refs_par_dossier[identifiant_dossier]
        ]
        rattaches += Scrutin.objects.filter(id__in=scrutin_ids, loi__isnull=True).update(
            loi_id=loi.id
        )
    return rattaches, len(lois_par_dossier)
