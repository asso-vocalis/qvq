"""Taux de présence et d'absence des parlementaires (encart « Focus » des fiches élus)."""
from django.db.models import Count, Q

from apps.elus.models import Elu
from apps.scrutins.models import Scrutin, filtre_legislature_an
from apps.votes.models import Vote
from integrations import assemblee_nationale as an
from integrations import senat as sn


def _absences_deduites_an(elu):
    """
    Scrutins de la législature AN en cours, depuis le début du mandat de
    `elu`, sur lesquels il n'a aucun vote enregistré : une absence déduite
    par complément. L'AN ne publie pas l'absence : sa catégorie « non
    votants » ne couvre que des cas procéduraux (la présidence, notamment).

    Calculée à la demande plutôt que stockée comme pour le Parlement
    européen : matérialiser ce complément pour toute l'Assemblée coûterait
    des millions de lignes pour un simple compteur.

    Renvoie (absences, scrutins éligibles) ; (0, 0) hors AN ou sans mandat
    en cours daté.
    """
    if elu.chambre != "AN" or not elu.mandat_en_cours or not elu.date_debut_mandat:
        return 0, 0
    scrutins_du_mandat = Scrutin.objects.filter(
        filtre_legislature_an(an.LEGISLATURE),
        chambre="AN",
        date_scrutin__gte=elu.date_debut_mandat,
    )
    eligibles = scrutins_du_mandat.count()
    absences = scrutins_du_mandat.exclude(votes__elu=elu).count()
    return absences, eligibles


def _participation_solennels_an(elu):
    """
    Présence de `elu` aux scrutins solennels de la législature en cours,
    même déduction que _absences_deduites_an. C'est le chiffre que les élus
    citent en général : l'afficher à côté du taux global évite de croire
    l'un des deux faux.

    Renvoie (présences, scrutins solennels éligibles) ; (0, 0) dans les
    mêmes cas que _absences_deduites_an.
    """
    if elu.chambre != "AN" or not elu.mandat_en_cours or not elu.date_debut_mandat:
        return 0, 0
    solennels = Scrutin.objects.filter(
        filtre_legislature_an(an.LEGISLATURE),
        chambre="AN",
        date_scrutin__gte=elu.date_debut_mandat,
        type_scrutin__in=Scrutin.TYPES_SOLENNELS,
    )
    return solennels.filter(votes__elu=elu).count(), solennels.count()


def _taux_absence_moyen_an(types_scrutin=None):
    """
    Taux d'absence déduite moyen des députés en mandat, pondéré par leurs
    scrutins éligibles : repère affiché à côté du taux de chaque fiche.

    Sans boucle sur les élus : ils n'ont que quelques dates de début de
    mandat distinctes (rentrée de la législature, remplacements), une
    requête par date suffit. Le résultat est mis en cache par l'appelant.
    `types_scrutin` restreint aux types donnés (scrutins solennels).
    None si aucun député n'est éligible.
    """
    filtre_type = Q(type_scrutin__in=types_scrutin) if types_scrutin else Q()
    filtre_type_vote = Q(scrutin__type_scrutin__in=types_scrutin) if types_scrutin else Q()
    dates_par_effectif = (
        Elu.objects.filter(chambre="AN", mandat_en_cours=True, date_debut_mandat__isnull=False)
        .values("date_debut_mandat")
        .annotate(nb_elus=Count("id"))
    )
    total_eligible = 0
    for ligne in dates_par_effectif:
        nb_scrutins = Scrutin.objects.filter(
            filtre_type,
            filtre_legislature_an(an.LEGISLATURE),
            chambre="AN",
            date_scrutin__gte=ligne["date_debut_mandat"],
        ).count()
        total_eligible += nb_scrutins * ligne["nb_elus"]
    if not total_eligible:
        return None
    total_votes_reels = Vote.objects.filter(
        filtre_type_vote,
        filtre_legislature_an(an.LEGISLATURE, chemin="scrutin__"),
        scrutin__chambre="AN",
        elu__chambre="AN",
        elu__mandat_en_cours=True,
        elu__date_debut_mandat__isnull=False,
    ).count()
    return (total_eligible - total_votes_reels) / total_eligible * 100


def _taux_presence_moyen_ue():
    """
    Taux de présence moyen des eurodéputés français en mandat. L'absence
    étant enregistrée à l'import (un Vote ABSENT), une agrégation suffit.
    None si aucun vote.
    """
    votes_ue = Vote.objects.filter(scrutin__chambre="UE", elu__mandat_en_cours=True)
    total = votes_ue.count()
    if not total:
        return None
    absents = votes_ue.filter(position=Vote.POSITION_ABSENT).count()
    return (total - absents) / total * 100


def _taux_presence_moyen_senat():
    """
    Taux de présence moyen des sénateurs en mandat sur le triennat en cours.
    Au Sénat, « n'a pas pris part » est un relevé officiel et exhaustif de
    chaque scrutin, pas une déduction : une agrégation suffit. None si aucun
    vote.
    """
    votes_triennat = Vote.objects.filter(
        scrutin__chambre="SENAT",
        elu__mandat_en_cours=True,
        scrutin__date_scrutin__gte=sn.DEBUT_TRIENNAT_COURANT,
    )
    total = votes_triennat.count()
    if not total:
        return None
    absents = votes_triennat.filter(position=Vote.POSITION_ABSENT).count()
    return (total - absents) / total * 100
