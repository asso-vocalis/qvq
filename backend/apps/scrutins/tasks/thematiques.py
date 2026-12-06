"""Thématiques des lois, déduites de mots-clés du titre."""
from celery import shared_task

from ..models import Loi, MotCle, Thematique

from .commun import logger


# Thématique d'une loi qu'aucun mot-clé ne classe.
THEMATIQUE_PAR_DEFAUT = "autre-non-classe"


def thematiques_depuis_titre(titre, mots_cles_par_thematique):
    """
    Codes des thématiques dont un mot-clé apparaît dans `titre` (sous-chaîne,
    sans casse), ou [THEMATIQUE_PAR_DEFAUT] : toute loi a au moins un thème.
    Les mots-clés sont fournis par l'appelant, la fonction reste pure.
    """
    titre_normalise = titre.lower()
    codes = [
        code
        for code, mots_cles in mots_cles_par_thematique.items()
        if any(mot_cle in titre_normalise for mot_cle in mots_cles)
    ]
    return codes or [THEMATIQUE_PAR_DEFAUT]


@shared_task
def assigner_thematiques_lois():
    """
    Recalcule les thématiques de toutes les lois d'après leur titre, pour
    qu'un mot-clé modifié dans l'admin s'applique aussi aux lois déjà
    classées.

    Déclenchement : Celery Beat, chaque jour, après tous les imports de
    lois ; ou manuel.

    Effets de bord : aucun appel réseau ; remplace Loi.thematiques de chaque
    loi.

    Retry : aucun, sans appel réseau : une erreur (mot-clé mal formé) doit
    remonter aussitôt.
    """
    thematique_id_par_code = dict(Thematique.objects.values_list("code", "id"))

    mots_cles_par_thematique = {}
    for code, mot in MotCle.objects.values_list("thematique__code", "mot"):
        mots_cles_par_thematique.setdefault(code, []).append(mot.lower())

    lois_traitees = 0
    for loi in Loi.objects.all().iterator():
        codes = thematiques_depuis_titre(loi.titre, mots_cles_par_thematique)
        ids = [thematique_id_par_code[code] for code in codes if code in thematique_id_par_code]
        loi.thematiques.set(ids)
        lois_traitees += 1

    logger.info("assigner_thematiques_lois: %s lois traitées", lois_traitees)
    return {"status": "ok", "lois_traitees": lois_traitees}
