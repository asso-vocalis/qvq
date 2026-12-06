"""Votes d'un élu présentés par loi (onglet Votes de la fiche élu)."""
from django.core.paginator import Paginator
from django.db.models import Case, Count, F, Max, Min, Q, When, Window
from django.db.models.functions import Coalesce, RowNumber

from apps.scrutins.models import Loi, Scrutin
from apps.votes.models import Vote

from .lois import Q_VOTE_ENSEMBLE

DOSSIERS_PAR_PAGE = 20

# Un texte budgétaire compte des centaines de scrutins : au-delà, l'accordéon
# renvoie à la liste paginée des votes de la loi.
VOTES_PAR_DOSSIER = 10


def page_de_dossiers(votes, tri, ordre, numero):
    """
    Page de dossiers tirée de `votes` (déjà filtrés) : une loi avec ses votes,
    ou un scrutin sans loi, seul, qui garde ainsi sa place parmi les lois. Une
    loi est datée de son vote le plus récent, du plus ancien en ordre croissant.
    """
    croissant = ordre == "asc"
    cle_tri = "titre" if tri == "scrutin" else "date"
    dossiers = (
        votes.order_by()
        .values(
            loi_pk=F("scrutin__loi_id"),
            scrutin_seul=Case(When(scrutin__loi__isnull=True, then=F("scrutin_id"))),
        )
        .annotate(
            date=(Min if croissant and cle_tri == "date" else Max)("scrutin__date_scrutin"),
            titre=Coalesce(Min("scrutin__loi__titre"), Min("scrutin__titre")),
            nombre=Count("pk"),
            **{
                f"nombre_{cle.lower()}": Count("pk", filter=Q(position=cle))
                for cle, _libelle in Vote.POSITION_CHOICES
            },
        )
        .order_by(cle_tri if croissant else f"-{cle_tri}", "loi_pk", "scrutin_seul")
    )
    page = Paginator(dossiers, DOSSIERS_PAR_PAGE).get_page(numero)
    page.object_list = list(page.object_list)
    _completer(page.object_list, votes, croissant and cle_tri == "date")
    return page


def _completer(dossiers, votes, croissant):
    """Ajoute à chaque dossier sa loi, ses premiers votes et son vote sur l'ensemble."""
    lois_pk = [d["loi_pk"] for d in dossiers if d["loi_pk"]]
    scrutins_seuls = [d["scrutin_seul"] for d in dossiers if d["scrutin_seul"]]
    lois = Loi.objects.prefetch_related("thematiques").in_bulk(lois_pk)
    votes = votes.order_by().select_related("scrutin__loi")
    ordre = ["scrutin__date_scrutin", "scrutin_id"]
    if not croissant:
        ordre = [f"-{champ}" for champ in ordre]

    votes_par_loi = {}
    for vote in (
        votes.filter(scrutin__loi__in=lois_pk)
        .annotate(
            rang=Window(RowNumber(), partition_by=F("scrutin__loi_id"), order_by=ordre)
        )
        .filter(rang__lte=VOTES_PAR_DOSSIER)
        .order_by(*ordre)
    ):
        votes_par_loi.setdefault(vote.scrutin.loi_id, []).append(vote)
    vote_seul = {vote.scrutin_id: vote for vote in votes.filter(scrutin__in=scrutins_seuls)}
    # Un texte est voté sur l'ensemble à chaque lecture : le dernier l'emporte.
    votes_ensemble = {
        vote.scrutin.loi_id: vote
        for vote in votes.filter(
            scrutin__in=Scrutin.objects.filter(Q_VOTE_ENSEMBLE, loi__in=lois_pk)
        ).order_by("scrutin__date_scrutin", "scrutin_id")
    }
    for dossier in dossiers:
        pk = dossier["loi_pk"]
        dossier["loi"] = lois.get(pk)
        dossier["votes"] = votes_par_loi.get(pk, [])
        dossier["vote_ensemble"] = votes_ensemble.get(pk)
        dossier["vote_seul"] = vote_seul.get(dossier["scrutin_seul"])
        dossier["positions"] = [
            {"cle": cle.lower(), "libelle": libelle, "nombre": dossier[f"nombre_{cle.lower()}"]}
            for cle, libelle in Vote.POSITION_CHOICES
            if dossier[f"nombre_{cle.lower()}"]
        ]
