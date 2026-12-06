"""Listes et fiches des partis et groupes politiques."""
from django.db.models import Case, Count, Exists, F, OuterRef, Q, Value, When
from django.http import Http404, HttpResponse, HttpResponseNotModified
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET
from django.views.generic import ListView

from apps.elus.models import CHAMBRE_CHOICES
from apps.partis.models import AppartenancePartis, LogoParti, Parti
from integrations import assemblee_nationale as an

from .elus import position_parti
from .listes import ListePagineeMixin, alpha, colonnes_triables

# Onglets de /partis/ : clé d'URL → (libellé, annotation qui y fait entrer
# un parti). Un parti siège dans autant d'onglets que de chambres ; un
# parti sans élu en mandat ne va que dans « Anciens partis ».
ONGLETS_PARTIS = {
    "an": ("Assemblée nationale", "an_membre_actuel"),
    "senat": ("Sénat", "senat_membre_actuel"),
    "ue": ("Parlement européen", "ue_membre_actuel"),
    "anciens": ("Anciens partis", None),
}
# Ancien filtre `?chambre=` : ses liens mènent à l'onglet correspondant.
ONGLET_PAR_CHAMBRE = {"AN": "an", "SENAT": "senat", "UE": "ue"}
COLONNES_PARTIS = {"nom": "Nom", "sigle": "Sigle"}


def _filtre_onglet(onglet):
    annotation = ONGLETS_PARTIS[onglet][1]
    return Q(**{annotation: True}) if annotation else Q(a_elu_actuel=False)


class PartiListView(ListePagineeMixin, ListView):
    model = Parti
    context_object_name = "partis"
    unites = ("parti", "partis")
    parametres_liste = ("onglet", "tri", "ordre", "par_page")
    cible = "#parti-page"

    def _annotes(self):
        # « Actuel » et chambres déduits des appartenances, jamais stockés. Un
        # membre actuel exige un élu en mandat ET une appartenance encore
        # ouverte : un élu en mandat a pu appartenir jadis à un parti disparu.
        def appartenances(**filtres):
            return AppartenancePartis.objects.filter(parti=OuterRef("pk"), **filtres)

        actuelles = {"elu__mandat_en_cours": True, "date_fin__isnull": True}
        return Parti.objects.annotate(
            a_elu_actuel=Exists(appartenances(**actuelles)),
            an_membre_actuel=Exists(appartenances(elu__chambre="AN", **actuelles)),
            senat_membre_actuel=Exists(appartenances(elu__chambre="SENAT", **actuelles)),
            ue_membre_actuel=Exists(appartenances(elu__chambre="UE", **actuelles)),
            # Pour un parti disparu, sans membre actuel : l'historique.
            an_membre_historique=Exists(appartenances(elu__chambre="AN")),
            senat_membre_historique=Exists(appartenances(elu__chambre="SENAT")),
            ue_membre_historique=Exists(appartenances(elu__chambre="UE")),
        )

    def get_queryset(self):
        self.onglet = self.request.GET.get("onglet", "")
        if self.onglet not in ONGLETS_PARTIS:
            self.onglet = ONGLET_PAR_CHAMBRE.get(self.request.GET.get("chambre"), "an")
        self.tri = self.request.GET.get("tri", "")
        if self.tri not in COLONNES_PARTIS:
            self.tri = "nom"
        self.ordre = "desc" if self.request.GET.get("ordre") == "desc" else "asc"
        champ = alpha(self.tri)
        return self._annotes().filter(_filtre_onglet(self.onglet)).order_by(
            champ.desc() if self.ordre == "desc" else champ.asc()
        )

    def get_template_names(self):
        # Requête htmx (onglet, tri, pagination) : le fragment de liste seul.
        if self._fragment_demande():
            return ["site/_parti_liste_fragment.html"]
        return ["site/parti_liste.html"]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Le nombre de chaque onglet dit ce qu'il contient sans l'ouvrir.
        nombres = self._annotes().aggregate(
            **{cle: Count("pk", filter=_filtre_onglet(cle)) for cle in ONGLETS_PARTIS}
        )
        context["onglets"] = [
            {"cle": cle, "libelle": libelle, "nombre": nombres[cle]}
            for cle, (libelle, _) in ONGLETS_PARTIS.items()
        ]
        context["onglet_actif"] = self.onglet
        context["onglet_actif_libelle"] = ONGLETS_PARTIS[self.onglet][0]
        context["colonnes"] = colonnes_triables(COLONNES_PARTIS, self.tri, self.ordre)
        page_obj = context["page_obj"]
        titre = f"Partis — {context['onglet_actif_libelle']}"
        if page_obj.number > 1:
            titre += f", page {page_obj.number}"
        context["titre_page"] = titre
        return context


# Onglets de la fiche d'un parti : clé d'URL → libellé.
ONGLETS_MEMBRES = {"actuels": "Membres actuels", "anciens": "Anciens membres"}
COLONNES_MEMBRES = {"nom": "Nom", "territoire": "Circonscription ou département"}
# Membre actuel : appartenance encore ouverte ET élu en mandat (même règle que
# la liste des partis).
Q_MEMBRE_ACTUEL = Q(date_fin__isnull=True, elu__mandat_en_cours=True)


class PartiDetailView(ListePagineeMixin, ListView):
    """
    Fiche d'un parti : sa place sur l'échiquier de chaque chambre où il
    siège, puis ses membres, paginés, actuels et anciens en onglets (avec
    l'historique des législatures, une liste unique serait illisible). La
    présidence du groupe passe en tête, quel que soit le tri.
    """

    context_object_name = "appartenances"
    template_name = "site/parti_detail.html"
    unites = ("membre", "membres")
    parametres_liste = ("onglet", "tri", "ordre", "par_page")
    cible = "#parti-membres"

    def get_queryset(self):
        self.parti = get_object_or_404(Parti, slug=self.kwargs["slug"])
        self.onglet = self.request.GET.get("onglet", "")
        if self.onglet not in ONGLETS_MEMBRES:
            self.onglet = "actuels"
        self.tri = self.request.GET.get("tri", "")
        if self.tri not in COLONNES_MEMBRES:
            self.tri = "nom"
        self.ordre = "desc" if self.request.GET.get("ordre") == "desc" else "asc"
        filtre = Q_MEMBRE_ACTUEL if self.onglet == "actuels" else ~Q_MEMBRE_ACTUEL
        noms = [alpha("elu__nom"), alpha("elu__prenom")]
        champs = noms if self.tri == "nom" else [alpha("elu__departement_nom"), F("elu__circonscription"), *noms]
        champs = [c.desc() if self.ordre == "desc" else c.asc() for c in champs]
        return (
            self.parti.appartenances.filter(filtre)
            .select_related("elu")
            .annotate(
                # « Président », « Présidente » : la source accorde la fonction.
                preside=Case(When(qualite__istartswith="présid", then=Value(True)), default=Value(False)),
            )
            .order_by(F("preside").desc(), *champs)
        )

    def get_template_names(self):
        # Requête htmx (onglet, tri, pagination) : la liste des membres seule.
        if self._fragment_demande():
            return ["site/_parti_membres_fragment.html"]
        return [self.template_name]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        parti = context["parti"] = self.parti
        nombres = parti.appartenances.aggregate(
            actuels=Count("pk", filter=Q_MEMBRE_ACTUEL), anciens=Count("pk", filter=~Q_MEMBRE_ACTUEL)
        )
        # Un onglet vide est masqué, sauf s'il est ouvert par son URL (comme
        # sur la fiche élu).
        context["onglets"] = [
            {"cle": cle, "libelle": libelle, "nombre": nombres[cle]}
            for cle, libelle in ONGLETS_MEMBRES.items()
            if nombres[cle] or cle == self.onglet
        ]
        context["onglet_actif"], context["onglet_actif_libelle"] = self.onglet, ONGLETS_MEMBRES[self.onglet]
        context["colonnes"] = colonnes_triables(COLONNES_MEMBRES, self.tri, self.ordre)
        if not context["htmx"]:
            # Existence seule : les octets du logo ne sont lus que par logo_parti.
            context["a_logo"] = LogoParti.objects.filter(parti=parti).exists()
            # Une place par chambre où le parti a des élus en mandat.
            chambres = set(
                parti.appartenances.filter(Q_MEMBRE_ACTUEL).values_list("elu__chambre", flat=True)
            )
            context["positions"] = [
                position
                for chambre in CHAMBRE_CHOICES
                if chambre[0] in chambres and (position := position_parti(parti.pk, chambre))
            ]
            # Badges sous le titre, comme la chambre d'un élu : celles où il
            # siège, ou, pour un parti disparu, celles où il a siégé.
            badges = chambres or set(parti.appartenances.values_list("elu__chambre", flat=True))
            context["chambres"] = [code for code, _ in CHAMBRE_CHOICES if code in badges]
            # À l'Assemblée, les apparentés occupent un siège du groupe sans en
            # être membres : les sièges les comptent, les membres non.
            apparentes = parti.appartenances.filter(Q_MEMBRE_ACTUEL, qualite__istartswith="apparent").count()
            context["apparentes"] = apparentes
            context["membres"] = nombres["actuels"] - apparentes
            if parti.identifiant_an:
                context["url_officielle"] = an.url_organe(parti.identifiant_an)
        titre = f"{parti.nom} ({parti.sigle})"
        if self.onglet == "anciens":
            titre += " — anciens membres"
        if context["page_obj"].number > 1:
            titre += f", page {context['page_obj'].number}"
        context["titre_page"] = titre
        return context


@require_GET
def logo_parti(request, slug):
    """
    Logo d'un parti déposé dans l'admin (voir LogoParti). ETag sur
    l'empreinte du contenu : un navigateur qui l'a déjà reçoit un 304 sans
    les octets. nosniff : le navigateur s'en tient au type vérifié au dépôt.
    """
    empreinte = (
        LogoParti.objects.filter(parti__slug=slug).values_list("empreinte", flat=True).first()
    )
    if empreinte is None:
        raise Http404("Pas de logo pour ce parti.")
    etag = f'"{empreinte}"'
    if etag in request.headers.get("If-None-Match", ""):
        reponse = HttpResponseNotModified()
    else:
        logo = LogoParti.objects.only("contenu", "type_mime").get(parti__slug=slug)
        reponse = HttpResponse(bytes(logo.contenu), content_type=logo.type_mime)
    reponse["ETag"] = etag
    reponse["Cache-Control"] = "public, max-age=86400"
    reponse["X-Content-Type-Options"] = "nosniff"
    return reponse
