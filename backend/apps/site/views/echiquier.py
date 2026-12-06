"""Échiquier d'une chambre : ses partis de gauche à droite, pour l'accueil et la fiche élu."""
from django.db.models import Count, Q

from apps.partis.models import Parti
from integrations import senat as sn

# Part de sénateurs sans groupe au-delà de laquelle l'échiquier annonce un
# renouvellement en cours : hors renouvellement, ils sont à peine quelques-uns.
SEUIL_SANS_GROUPE_RENOUVELLEMENT = 0.10


def spectre_chambre(chambre):
    """
    Échiquier d'une chambre (`(code, libellé)`) : ses partis ayant des élus en
    mandat, de gauche à droite, ou None s'il n'y en a aucun. Les sénateurs
    sans groupe sont comptés à part, hors de l'axe : au renouvellement, les
    réélus en attente de rattachement formeraient sinon un faux bloc au
    centre. Le renouvellement est annoncé d'après les données (part de sans
    groupe), sans date codée en dur.
    """
    code, label = chambre
    partis = list(
        Parti.objects.annotate(
            effectif_actuel=Count(
                "appartenances",
                filter=Q(
                    appartenances__elu__mandat_en_cours=True,
                    appartenances__date_fin__isnull=True,
                    appartenances__elu__chambre=code,
                ),
                distinct=True,
            )
        )
        .filter(effectif_actuel__gt=0)
        .order_by("position_politique")
    )
    sans_groupe = next((p for p in partis if p.sigle == sn.CODE_GROUPE_AUCUN), None)
    partis = [p for p in partis if p is not sans_groupe]
    if not partis and not sans_groupe:
        return None
    effectif_sans_groupe = sans_groupe.effectif_actuel if sans_groupe else 0
    effectif_total = sum(p.effectif_actuel for p in partis) + effectif_sans_groupe
    return {
        "chambre": code,
        "label": label,
        "partis": partis,
        "sans_groupe": sans_groupe,
        "effectif_positionne": effectif_total - effectif_sans_groupe,
        "effectif_total": effectif_total,
        "renouvellement_en_cours": (
            effectif_sans_groupe > SEUIL_SANS_GROUPE_RENOUVELLEMENT * effectif_total
        ),
    }
