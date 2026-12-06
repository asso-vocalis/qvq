"""Rôles législatifs AN (auteurs, rapporteurs) depuis les dossiers législatifs."""
from celery import shared_task

from apps.elus.models import Elu
from config.taches import DUREE_IMPORT_HISTORIQUE
from integrations import assemblee_nationale as an

from ..models import Loi, RoleLoi

from .commun import ERREURS_RESEAU, logger

TAILLE_LOT_ROLES = 5000


# Type de rapporteur inconnu de la source : rôle ignoré.
ROLE_PAR_TYPE_RAPPORTEUR = {
    "rapporteur": RoleLoi.ROLE_RAPPORTEUR,
    "rapporteur pour avis": RoleLoi.ROLE_RAPPORTEUR_AVIS,
    "rapporteur spécial": RoleLoi.ROLE_RAPPORTEUR_SPECIAL,
    "rapporteur général": RoleLoi.ROLE_RAPPORTEUR_GENERAL,
}


def _rapporteurs_dans_actes(acte_legislatif):
    """
    `(acteurRef, typeRapporteur)` de tous les rapporteurs de l'arbre des
    actes d'un dossier, à tous les niveaux, Sénat compris. Fonction pure.
    """
    for acte in an.comme_liste(acte_legislatif):
        for rapporteur in an.comme_liste((acte.get("rapporteurs") or {}).get("rapporteur")):
            yield an.texte(rapporteur.get("acteurRef")), an.texte(rapporteur.get("typeRapporteur"))
        yield from _rapporteurs_dans_actes((acte.get("actesLegislatifs") or {}).get("acteLegislatif"))


def roles_depuis_dossier(dossier):
    """
    Rôles d'un dossier AN, `[{"identifiant_source_elu", "role"}]` : auteurs
    d'une proposition de loi (un projet de loi n'en a pas, il vient du
    Gouvernement) et rapporteurs à toute étape. Ni filtrés ni dédoublonnés :
    l'appelant ne garde que les députés connus, l'upsert écarte les doublons.
    Fonction pure.
    """
    roles = []
    initiateur = dossier.get("initiateur") or {}
    for acteur in an.comme_liste((initiateur.get("acteurs") or {}).get("acteur")):
        identifiant = an.texte(acteur.get("acteurRef"))
        if identifiant:
            roles.append({"identifiant_source_elu": identifiant, "role": RoleLoi.ROLE_AUTEUR})

    actes = (dossier.get("actesLegislatifs") or {}).get("acteLegislatif")
    for identifiant, type_rapporteur in _rapporteurs_dans_actes(actes):
        role = ROLE_PAR_TYPE_RAPPORTEUR.get(type_rapporteur)
        if identifiant and role:
            roles.append({"identifiant_source_elu": identifiant, "role": role})
    return roles


def _importer_roles_legislatifs_an(legislatures):
    """
    Insère les rôles des lois et députés déjà en base pour chaque législature
    de `legislatures`. Renvoie (rôles à insérer avant dédoublonnage, rôles
    ignorés). Les erreurs réseau remontent à la tâche.
    """
    lois_id_par_identifiant = dict(
        Loi.objects.filter(chambre="AN").values_list("identifiant_source", "id")
    )
    elus_id_par_identifiant = dict(
        Elu.objects.filter(chambre="AN").values_list("identifiant_source", "id")
    )

    a_creer = []
    roles_ignores = 0
    for legislature in legislatures:
        for dossier in an.iter_dossiers_legislatifs(legislature):
            loi_id = lois_id_par_identifiant.get(an.texte(dossier["uid"]))
            if loi_id is None:
                continue
            for role in roles_depuis_dossier(dossier):
                elu_id = elus_id_par_identifiant.get(role["identifiant_source_elu"])
                if elu_id is None:
                    roles_ignores += 1
                    continue
                a_creer.append(RoleLoi(elu_id=elu_id, loi_id=loi_id, role=role["role"]))

    RoleLoi.objects.bulk_create(
        a_creer,
        ignore_conflicts=True,
        batch_size=TAILLE_LOT_ROLES,
    )
    return len(a_creer), roles_ignores


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_roles_legislatifs_depuis_source(self):
    """
    Rattache aux lois AN déjà en base leurs auteurs et rapporteurs (fiche
    élu : « lois portées »). Les rapporteurs du Sénat, présents dans la
    source sous un autre identifiant, sont ignorés. Un seul rôle « Auteur »
    pour tous les signataires : l'ordre de la source n'est pas un rang.

    Déclenchement : Celery Beat, chaque nuit, après l'import des scrutins et
    des élus ; ou manuel.

    Effets de bord : télécharge l'archive « dossiers législatifs » de l'AN ;
    insertion en masse de RoleLoi, doublons ignorés (contrainte elu, loi,
    rôle). Ne crée aucune loi, ne supprime rien.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        roles, roles_ignores = _importer_roles_legislatifs_an([an.LEGISLATURE])
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_roles_legislatifs_depuis_source: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_roles_legislatifs_depuis_source: %s rôles importés (avant dédoublonnage "
        "par l'upsert), %s ignorés (acteur non résolu en Elu(chambre=AN), typiquement un "
        "rapporteur côté Sénat)",
        roles,
        roles_ignores,
    )
    return {"status": "ok", "roles": roles, "roles_ignores": roles_ignores}


@shared_task(bind=True, max_retries=3, default_retry_delay=300, **DUREE_IMPORT_HISTORIQUE)
def importer_roles_legislatifs_legislatures_anterieures(self):
    """
    Même rattachement pour les législatures closes. Leurs lois viennent du
    rattachement par les dossiers : lancer cette tâche après
    importer_rattachements_scrutin_dossier_legislatures_anterieures.

    Déclenchement : manuel uniquement, après l'import des scrutins et des
    élus de ces législatures.

    Effets de bord : télécharge l'archive « dossiers législatifs » de chaque
    législature ; insertion en masse de RoleLoi, doublons ignorés. Aucune
    suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        roles, roles_ignores = _importer_roles_legislatifs_an(an.LEGISLATURES_ANTERIEURES)
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_roles_legislatifs_legislatures_anterieures: erreur réseau, nouvelle "
            "tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_roles_legislatifs_legislatures_anterieures: %s rôles importés (avant "
        "dédoublonnage par l'upsert), %s ignorés",
        roles,
        roles_ignores,
    )
    return {"status": "ok", "roles": roles, "roles_ignores": roles_ignores}
