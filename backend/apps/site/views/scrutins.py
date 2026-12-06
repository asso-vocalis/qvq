"""Listes et fiches des scrutins."""
import unicodedata
from collections import defaultdict

from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404
from django.views.generic import ListView

from apps.partis.models import AppartenancePartis, Parti
from apps.scrutins.models import Scrutin, filtre_legislature_an
from apps.site.hemicycle import disposer_sieges
from apps.votes.models import Vote
from integrations import assemblee_nationale as an
from integrations import senat as sn

from .listes import ListePagineeMixin, alpha, colonnes_triables


def _sessions_senat_couvertes():
    """
    Sessions du Sénat présentes en base, de la plus ancienne à la plus
    récente : les sessions closes, importées à la main, puis celles que
    l'import quotidien rejoue.
    """
    return [*sn.SESSIONS_ANTERIEURES, *sn.SESSIONS]


# Colonnes triables de /scrutins/ : clé d'URL → libellé. Sans tri choisi,
# du plus récent au plus ancien.
COLONNES_SCRUTINS = {"scrutin": "Scrutin", "date": "Date", "resultat": "Résultat"}


def _ordre_scrutins(tri, ordre):
    """Expressions d'ordre pour la colonne `tri`, dans le sens `ordre` ; à égalité, le plus récent d'abord."""
    champ = {"scrutin": alpha("titre"), "date": F("date_scrutin"), "resultat": F("resultat")}[tri]
    champ = champ.desc() if ordre == "desc" else champ.asc()
    if tri == "date":
        return [champ, F("pk").desc() if ordre == "desc" else F("pk").asc()]
    return [champ, F("date_scrutin").desc(), F("pk").desc()]


class ScrutinListView(ListePagineeMixin, ListView):
    model = Scrutin
    context_object_name = "scrutins"
    unites = ("scrutin", "scrutins")
    parametres_liste = ("q", "chambre", "periode", "tri", "ordre", "par_page")
    cible = "#scrutin-page"

    def get_queryset(self):
        self.tri = self.request.GET.get("tri", "")
        if self.tri not in COLONNES_SCRUTINS:
            self.tri = "date"
        self.ordre = self.request.GET.get("ordre", "")
        if self.ordre not in {"asc", "desc"}:
            self.ordre = "desc" if self.tri == "date" else "asc"
        return self._filtres().order_by(*_ordre_scrutins(self.tri, self.ordre))

    def _filtres(self):
        queryset = super().get_queryset().select_related("loi")

        chambre = self.request.GET.get("chambre")
        if chambre in {"AN", "SENAT", "UE"}:
            queryset = queryset.filter(chambre=chambre)

        recherche = self.request.GET.get("q", "").strip()
        if recherche:
            # Chaque mot doit figurer dans le titre, dans n'importe quel ordre.
            for mot in recherche.split():
                queryset = queryset.filter(titre__sans_accent__icontains=mot)

        # Pas de période pour le Parlement européen : le filtre de chambre suffit.
        periode = self.request.GET.get("periode", "")
        if "-" in periode:
            chambre_periode, valeur = periode.split("-", 1)
            if chambre_periode == "AN" and valeur in {an.LEGISLATURE, *an.LEGISLATURES_ANTERIEURES}:
                queryset = queryset.filter(filtre_legislature_an(valeur))
            elif chambre_periode == "SENAT" and valeur in _sessions_senat_couvertes():
                queryset = queryset.filter(chambre="SENAT", periode=valeur)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Options de « Période » tirées des connecteurs : une législature ou une
        # session ajoutée à l'import apparaît d'elle-même.
        context["periodes_an"] = [an.LEGISLATURE, *an.LEGISLATURES_ANTERIEURES]
        context["periodes_senat"] = list(reversed(_sessions_senat_couvertes()))
        context["colonnes"] = colonnes_triables(COLONNES_SCRUTINS, self.tri, self.ordre, decroissantes={"date"})
        # Le formulaire de filtres reporte en champs cachés tri et taille de page.
        context["caches_filtres"] = [
            (cle, valeur) for cle in ("tri", "ordre", "par_page") if (valeur := self.request.GET.get(cle, ""))
        ]
        titre = "Scrutins"
        recherche = self.request.GET.get("q", "").strip()
        if recherche:
            titre += f" — recherche « {recherche[:100]} »"
        if context["page_obj"].number > 1:
            titre += f", page {context['page_obj'].number}"
        context["titre_page"] = titre
        return context

    def get_template_names(self):
        # Requête htmx (recherche, filtres, tri, pagination) : le fragment de
        # liste seul, sauf pour une restauration d'historique.
        if self._fragment_demande():
            return ["site/_scrutin_liste_fragment.html"]
        return ["site/scrutin_liste.html"]


# Colonnes triables des votes d'un scrutin ; sans tri choisi, par nom.
COLONNES_VOTES = {"elu": "Élu", "parti": "Parti", "position": "Position"}
# Valeur de ?parti= pour les élus sans parti à la date du scrutin, qu'aucun
# slug de parti ne porte (« Non rattaché » n'est pas un parti en base).
PARTI_AUCUN = "aucun"
RANG_POSITION = {code: rang for rang, (code, _) in enumerate(Vote.POSITION_CHOICES)}


def _cle_alpha(texte):
    """Même ordre que alpha() côté base : sans accent ni casse."""
    return unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()


def _cle_parti(vote):
    # « Non rattaché » après les sigles.
    return (vote.parti_au_vote is None, _cle_alpha(getattr(vote.parti_au_vote, "sigle", "")))


def _cle_position(vote):
    return RANG_POSITION.get(vote.position, len(RANG_POSITION))


def trier_votes(votes, tri, ordre):
    """
    Votes triés par la colonne `tri`, dans le sens `ordre` ; à égalité,
    toujours par nom de A à Z (le tri de Python est stable, même inversé).
    """
    votes = sorted(votes, key=lambda vote: (_cle_alpha(vote.elu.nom), _cle_alpha(vote.elu.prenom)))
    if tri == "elu":
        return votes[::-1] if ordre == "desc" else votes
    cle = _cle_parti if tri == "parti" else _cle_position
    return sorted(votes, key=cle, reverse=ordre == "desc")


# Colonnes triables de la répartition par parti ; « Parti » trie par sigle.
COLONNES_PARTIS = {
    "parti": "Parti", "pour": "Pour", "contre": "Contre",
    "abstention": "Abstention", "absent": "Absent", "effectif": "Effectif",
}


def trier_partis(lignes, tri, ordre):
    """
    Lignes (parti, compteur) triées par la colonne `tri` ; à égalité, par
    sigle de A à Z, « Non rattaché » en dernier (tri stable, même inversé).
    """
    lignes = sorted(lignes, key=lambda ligne: (ligne[0] is None, _cle_alpha(getattr(ligne[0], "sigle", ""))))
    if tri == "parti":
        return lignes[::-1] if ordre == "desc" else lignes
    return sorted(lignes, key=lambda ligne: ligne[1][tri], reverse=ordre == "desc")


# Sièges de chaque chambre, fixés par la loi : ceux qu'aucun élu recensé
# n'occupe apparaissent vides. Pas d'équivalent pour les eurodéputés
# français, dont les absents sont déjà déduits par complément.
SIEGES_PAR_CHAMBRE = {"AN": 577, "SENAT": 348}
LIBELLE_POSITION = dict(Vote.POSITION_CHOICES)


def sieges_hemicycle(votes, membres_sans_vote, nombre_sieges):
    """
    Sièges de l'hémicycle de la fiche : un par vote, un par membre d'un
    groupe à la date du scrutin sans vote recensé (élus `membres_sans_vote`,
    leur parti en `parti_au_vote`), puis des sièges vides jusqu'à
    `nombre_sieges`. Partis de la gauche à la droite
    (Parti.position_politique), « Non rattaché » et sièges vides à droite ;
    dans un parti, les votes groupés par position. Coordonnées en chaînes,
    à l'abri de la virgule décimale de la locale.
    """
    occupes = [
        {
            "elu": vote.elu, "parti": vote.parti_au_vote, "position": vote.position,
            "siege": vote.siege, "par_delegation": vote.par_delegation,
        }
        for vote in votes
    ] + [
        {"elu": elu, "parti": elu.parti_au_vote, "position": None, "siege": None, "par_delegation": None}
        for elu in membres_sans_vote
    ]
    occupes.sort(key=lambda siege: (
        siege["parti"].position_politique if siege["parti"] else 10**9,
        _cle_alpha(getattr(siege["parti"], "sigle", "")),
        RANG_POSITION.get(siege["position"], len(RANG_POSITION)),
    ))
    vides = [
        {"elu": None, "parti": None, "position": None, "siege": None, "par_delegation": None}
        for _ in range(nombre_sieges - len(occupes))
    ]
    sieges = occupes + vides
    positions, rayon = disposer_sieges(len(sieges))
    for (x, y), siege in zip(positions, sieges):
        siege.update(x=f"{x * 100:.2f}", y=f"{y * 100:.2f}")
        siege["cle"] = siege["position"].lower() if siege["position"] else "vide"
        siege["libelle"] = LIBELLE_POSITION.get(siege["position"], "")
    return {"rayon": f"{rayon * 100:.2f}", "sieges": sieges}


class ScrutinDetailView(ListePagineeMixin, ListView):
    """
    Fiche d'un scrutin : son résultat, la répartition des votes par parti
    (le parti de chaque élu au jour du scrutin, pas son parti actuel), puis
    la liste paginée et triable des votes. Cliquer sur un parti ou une
    position de la répartition filtre cette liste.
    """

    context_object_name = "votes_filtres"
    template_name = "site/scrutin_detail.html"
    unites = ("vote", "votes")
    parametres_liste = (
        "q", "position", "parti", "delegation", "tri", "ordre", "tri_partis", "ordre_partis", "par_page",
    )
    cible = "#scrutin-votes"

    def get_queryset(self):
        self.scrutin = get_object_or_404(
            Scrutin.objects.select_related("loi").prefetch_related("votes__elu__appartenances__parti"),
            slug=self.kwargs["slug"],
        )
        self.tous_les_votes = list(self.scrutin.votes.all())
        for vote in self.tous_les_votes:
            vote.parti_au_vote = vote.elu.parti_a_la_date(self.scrutin.date_scrutin)

        # Filtres appliqués en Python sur les votes déjà chargés, dont le
        # parti au jour du scrutin est déjà résolu.
        votes = self.tous_les_votes
        self.position = self.request.GET.get("position", "")
        if self.position in RANG_POSITION:
            votes = [vote for vote in votes if vote.position == self.position]
        self.delegation = self.request.GET.get("delegation") == "1"
        if self.delegation:
            votes = [vote for vote in votes if vote.par_delegation]
        self.parti_slug = self.request.GET.get("parti", "")
        if self.parti_slug:
            votes = [
                vote for vote in votes
                if getattr(vote.parti_au_vote, "slug", PARTI_AUCUN) == self.parti_slug
            ]
        recherche = self.request.GET.get("q", "").strip()
        if recherche:
            # La recherche passe par la base (sans_accent, comme ailleurs sur le
            # site) mais ne renvoie que des identifiants, pour garder les votes
            # déjà chargés et leur parti résolu.
            votes_qs = self.scrutin.votes.all()
            for mot in recherche.split():
                votes_qs = votes_qs.filter(
                    Q(elu__nom__sans_accent__icontains=mot) | Q(elu__prenom__sans_accent__icontains=mot)
                )
            ids_matchant = set(votes_qs.values_list("id", flat=True))
            votes = [vote for vote in votes if vote.id in ids_matchant]

        self.tri = self.request.GET.get("tri", "")
        if self.tri not in COLONNES_VOTES:
            self.tri = "elu"
        self.ordre = "desc" if self.request.GET.get("ordre") == "desc" else "asc"
        return trier_votes(votes, self.tri, self.ordre)

    def get_template_names(self):
        # Requête htmx (filtres, répartition, tri, pagination) : la
        # répartition et les votes seuls.
        if self._fragment_demande():
            return ["site/_scrutin_votes_fragment.html"]
        return [self.template_name]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        scrutin = context["scrutin"] = self.scrutin
        context["a_des_votes"] = bool(self.tous_les_votes)
        date_scrutin = scrutin.date_scrutin

        # Clé None : élus sans appartenance connue à cette date (« Non rattaché »).
        compteur_par_parti = defaultdict(lambda: {"pour": 0, "contre": 0, "abstention": 0, "absent": 0})
        for vote in self.tous_les_votes:
            compteur_par_parti[vote.parti_au_vote][vote.position.lower()] += 1
        # Effectif de chaque parti dans la chambre à la date du scrutin, repère
        # de mobilisation à côté des votes. Limité à la chambre : un sigle
        # présent dans les deux serait gonflé par des élus qui ne votent pas ici.
        appartenances_a_la_date = (
            AppartenancePartis.objects.filter(date_debut__lte=date_scrutin)
            .filter(Q(date_fin__isnull=True) | Q(date_fin__gte=date_scrutin))
            .filter(elu__chambre=scrutin.chambre)
        )
        effectifs_par_parti = {
            ligne["parti"]: ligne["effectif"]
            for ligne in appartenances_a_la_date.values("parti").annotate(effectif=Count("id"))
        }
        # Les partis présents dans la chambre mais sans aucun vote sur ce scrutin
        # (motion de censure : seuls les votants sont nommés) restent affichés,
        # avec leur effectif et zéro vote, plutôt que de disparaître.
        partis_avec_votes = {parti.pk for parti in compteur_par_parti if parti}
        for parti in Parti.objects.filter(pk__in=effectifs_par_parti.keys() - partis_avec_votes):
            compteur_par_parti[parti] = {"pour": 0, "contre": 0, "abstention": 0, "absent": 0}
        for parti, compteur in compteur_par_parti.items():
            compteur["total"] = sum(compteur.values())
            compteur["effectif"] = effectifs_par_parti.get(parti.pk if parti else None, 0)
            compteur["cle"] = parti.slug if parti else PARTI_AUCUN
        # Tri propre au tableau (?tri_partis=), distinct de celui des votes.
        tri_partis = self.request.GET.get("tri_partis", "")
        if tri_partis not in COLONNES_PARTIS:
            tri_partis = "parti"
        ordre_partis = "desc" if self.request.GET.get("ordre_partis") == "desc" else "asc"
        context["votes_par_parti"] = trier_partis(compteur_par_parti.items(), tri_partis, ordre_partis)
        context["colonnes_partis"] = colonnes_triables(
            COLONNES_PARTIS, tri_partis, ordre_partis, decroissantes=COLONNES_PARTIS.keys() - {"parti"}
        )
        if not context["htmx"]:
            # Hors du bloc remplacé par htmx : calculé une fois, à l'ouverture.
            # Membres d'un groupe à cette date sans vote recensé : à l'AN, les
            # absents, que la source ne nomme pas.
            votants = {vote.elu_id for vote in self.tous_les_votes}
            membres_sans_vote = {}
            for appartenance in appartenances_a_la_date.exclude(elu_id__in=votants).select_related("elu", "parti"):
                appartenance.elu.parti_au_vote = appartenance.parti
                membres_sans_vote.setdefault(appartenance.elu_id, appartenance.elu)
            context["hemicycle"] = sieges_hemicycle(
                self.tous_les_votes,
                membres_sans_vote.values(),
                SIEGES_PAR_CHAMBRE.get(scrutin.chambre, 0),
            )
            context["sans_vote"] = len(context["hemicycle"]["sieges"]) - len(self.tous_les_votes)
        context["parti_actif"] = self.parti_slug

        # Résultat d'ensemble, sur tous les votes : les filtres ne portent que
        # sur la liste.
        nombres = defaultdict(int)
        for vote in self.tous_les_votes:
            nombres[vote.position] += 1
        context["repartition"] = [
            {"code": code, "cle": code.lower(), "libelle": libelle, "nombre": nombres[code],
             "active": code == self.position}
            for code, libelle in Vote.POSITION_CHOICES
        ]
        context["total_votes"] = len(self.tous_les_votes)
        # Délégations publiées par la seule AN : sans aucune, ni filtre ni légende.
        context["delegations"] = sum(1 for vote in self.tous_les_votes if vote.par_delegation)
        context["delegation_active"] = self.delegation

        context["parti_filtre_options"] = sorted(
            {vote.parti_au_vote for vote in self.tous_les_votes if vote.parti_au_vote},
            key=lambda parti: _cle_alpha(parti.sigle),
        )
        context["avec_non_rattaches"] = None in compteur_par_parti
        context["parti_aucun"] = PARTI_AUCUN
        context["colonnes"] = colonnes_triables(COLONNES_VOTES, self.tri, self.ordre)
        context["caches_filtres"] = [
            (cle, valeur) for cle in ("tri", "ordre", "tri_partis", "ordre_partis", "par_page")
            if (valeur := self.request.GET.get(cle, ""))
        ]
        titre = scrutin.titre
        if context["page_obj"].number > 1:
            titre += f", page {context['page_obj'].number}"
        context["titre_page"] = titre
        return context
