"""Listes et fiches des élus, nationaux et territoriaux."""
from datetime import date
from urllib.parse import urlsplit

from django.core.paginator import Paginator
from django.db.models import BooleanField, Case, Count, F, Q, Value, When
from django.http import Http404, HttpResponse, HttpResponseNotModified, QueryDict
from django.shortcuts import get_object_or_404, render
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_GET
from django.views.generic import DetailView, ListView

from apps.elus.models import Elu, GroupeParlementaire, PhotoElu
from apps.elus_territoriaux.models import (
    ECHELON_CHOICES,
    ECHELON_COMMUNE,
    ECHELON_DEPARTEMENT,
    ECHELON_EPCI,
    ECHELON_REGION,
    EluTerritorial,
)
from apps.scrutins.models import Loi, Scrutin, filtre_legislature_an
from apps.votes.models import Vote
from config.cache import memoiser
from integrations import assemblee_nationale as an
from integrations import parlement_europeen as pe
from integrations import senat as sn

from .accord_groupe import accord_groupe
from .dossiers_votes import page_de_dossiers
from .echiquier import spectre_chambre
from .listes import ListePagineeMixin, alpha, colonnes_triables
from .presence import _absences_deduites_an, _participation_solennels_an, _taux_absence_moyen_an, _taux_presence_moyen_senat, _taux_presence_moyen_ue


# Champ du « lieu » de chaque échelon territorial, filtre principal de la liste.
CHAMP_LIEU_PAR_ECHELON_TERRITORIAL = {
    ECHELON_COMMUNE: "commune_nom",
    ECHELON_EPCI: "epci_nom",
    ECHELON_DEPARTEMENT: "departement_nom",
    ECHELON_REGION: "region_nom",
}

# Libellés du filtre « lieu » par échelon, pour elu_liste.html.
LIBELLES_ECHELON_TERRITORIAL = {
    ECHELON_COMMUNE: {
        "label": "Commune",
        "article": "une commune",
        "exemple": "Montpellier",
    },
    ECHELON_EPCI: {
        "label": "Intercommunalité (EPCI)",
        "article": "une intercommunalité",
        "exemple": "Montpellier Méditerranée Métropole",
    },
    ECHELON_DEPARTEMENT: {
        "label": "Département",
        "article": "un département",
        "exemple": "Hérault",
    },
    ECHELON_REGION: {
        "label": "Région",
        "article": "une région",
        "exemple": "Occitanie",
    },
}


def _filtre_nom_prenom(queryset, recherche, champs=("nom", "prenom")):
    """
    Chaque mot doit figurer dans l'un des `champs` (nom ou prénom par
    défaut), sans accent ni casse : « Dupont Jean » comme « jean dupont »
    trouvent Jean Dupont. Sert à Elu et à EluTerritorial.
    """
    for mot in recherche.split():
        condition = Q()
        for champ in champs:
            condition |= Q(**{f"{champ}__sans_accent__icontains": mot})
        queryset = queryset.filter(condition)
    return queryset


# Colonnes triables de la liste des élus (clé d'URL → libellé). Sans tri
# choisi, les élus nationaux vont par nom ; les territoriaux gardent l'ordre
# de pertinence de _queryset_territoriale (lieu exact d'abord).
COLONNES_ELUS_NATIONAUX = {"nom": "Nom", "territoire": "Circonscription ou département"}
COLONNES_ELUS_TERRITORIAUX = {"nom": "Nom", "territoire": "Fonction et lieu"}
# Paramètres d'URL de la liste, reportés d'un formulaire à l'autre.
PARAMETRES_LISTE_ELUS = ("q", "echelon", "chambre", "statut", "lieu", "tri", "ordre", "par_page")


def _ordre_elus(tri, ordre, echelon):
    """Expressions d'ordre de la liste pour la colonne `tri`, dans le sens `ordre`."""
    noms = [alpha("nom"), alpha("prenom")]
    if tri == "nom":
        champs = noms
    elif echelon in CHAMP_LIEU_PAR_ECHELON_TERRITORIAL:
        champs = [alpha(CHAMP_LIEU_PAR_ECHELON_TERRITORIAL[echelon]), *noms]
    else:
        champs = [alpha("departement_nom"), F("circonscription"), *noms]
    return [champ.desc() if ordre == "desc" else champ.asc() for champ in champs]


class EluListView(ListePagineeMixin, ListView):
    context_object_name = "elus"
    unites = ("élu", "élus")
    parametres_liste = PARAMETRES_LISTE_ELUS
    cible = "#elu-page"

    def get_queryset(self):
        # Élus nationaux (Elu) ou territoriaux (EluTerritorial) selon `echelon` :
        # deux modèles distincts, donc deux requêtes.
        self.echelon = self.request.GET.get("echelon", "")
        territorial = self.echelon in CHAMP_LIEU_PAR_ECHELON_TERRITORIAL
        self.tri = self.request.GET.get("tri", "")
        if self.tri not in COLONNES_ELUS_NATIONAUX:
            self.tri = "" if territorial else "nom"
        self.ordre = "desc" if self.request.GET.get("ordre") == "desc" else "asc"
        recherche = self.request.GET.get("q", "").strip()[:LONGUEUR_MAX_RECHERCHE]
        if territorial:
            queryset = self._queryset_territoriale(self.echelon, recherche)
        else:
            queryset = self._queryset_nationale(recherche)
        return queryset.order_by(*_ordre_elus(self.tri, self.ordre, self.echelon)) if self.tri else queryset

    def _queryset_nationale(self, recherche):
        queryset = Elu.objects.all()
        chambre = self.request.GET.get("chambre")
        if chambre in {"AN", "SENAT", "UE"}:
            queryset = queryset.filter(chambre=chambre)
        # « Actuels » par défaut : avec l'historique des législatures, la liste
        # complète est surtout faite d'anciens élus.
        statut = self.request.GET.get("statut", "actuels")
        if statut == "actuels":
            queryset = queryset.filter(mandat_en_cours=True)
        elif statut == "anciens":
            queryset = queryset.filter(mandat_en_cours=False)
        if recherche:
            # Le territoire aussi : « hérault » ou « Jean Gironde » trouvent l'élu.
            queryset = _filtre_nom_prenom(
                queryset, recherche, ("nom", "prenom", "departement_nom", "circonscription")
            )
        return queryset

    def _queryset_territoriale(self, echelon, recherche):
        lieu = self.request.GET.get("lieu", "").strip()
        # Sans lieu ni nom, aucune requête : la liste complète des élus locaux
        # n'aurait aucun sens. Le gabarit affiche alors une invite plutôt qu'un
        # « aucun élu » trompeur.
        self.recherche_territoriale_vide = not lieu and not recherche
        if self.recherche_territoriale_vide:
            return EluTerritorial.objects.none()
        queryset = EluTerritorial.objects.filter(echelon=echelon)
        if lieu:
            champ = CHAMP_LIEU_PAR_ECHELON_TERRITORIAL[echelon]
            queryset = queryset.filter(**{f"{champ}__sans_accent__icontains": lieu})
            # La commune exacte (« Montpellier ») avant les noms qui la
            # contiennent (« Montpellier-de-Médillan »).
            queryset = queryset.annotate(
                correspondance_exacte=Case(
                    When(**{f"{champ}__sans_accent__iexact": lieu}, then=Value(True)),
                    default=Value(False),
                    output_field=BooleanField(),
                )
            ).order_by("-correspondance_exacte", "departement_nom", "nom", "prenom")
        if recherche:
            queryset = _filtre_nom_prenom(queryset, recherche)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["echelon_selectionne"] = self.echelon
        context["libelle_lieu"] = LIBELLES_ECHELON_TERRITORIAL.get(self.echelon)
        context["recherche_territoriale_vide"] = getattr(
            self, "recherche_territoriale_vide", False
        )
        libelles = COLONNES_ELUS_TERRITORIAUX if context["libelle_lieu"] else COLONNES_ELUS_NATIONAUX
        context["colonnes"] = colonnes_triables(libelles, self.tri, self.ordre)
        # Le formulaire de filtres reporte en champs cachés tri et taille de page.
        context["caches_filtres"] = [
            (cle, valeur) for cle in ("tri", "ordre", "par_page") if (valeur := self.request.GET.get(cle, ""))
        ]
        page_obj = context["page_obj"]
        titre = "Élus"
        if self.request.GET.get("q", "").strip():
            titre += f" — recherche « {self.request.GET['q'].strip()[:LONGUEUR_MAX_RECHERCHE]} »"
        if page_obj.number > 1:
            titre += f", page {page_obj.number}"
        context["titre_page"] = titre
        if context["recherche_territoriale_vide"]:
            context["annonce"] = ""
        return context

    def get_template_names(self):
        # Requête htmx (filtres, pagination) : le fragment de liste seul, sauf
        # pour une restauration d'historique, qui attend la page entière.
        if self._fragment_demande():
            return ["site/_elu_liste_fragment.html"]
        return ["site/elu_liste.html"]


def position_echiquier(elu):
    """
    Place du parti actuel de `elu` sur l'échiquier de sa chambre, ou None :
    ancien élu (l'échiquier ne compte que les élus en mandat), élu sans
    appartenance en cours, ou parti absent de l'échiquier.
    """
    if not elu.mandat_en_cours:
        return None
    appartenance = next((a for a in elu.appartenances.all() if a.date_fin is None), None)
    if appartenance is None:
        return None
    return position_parti(appartenance.parti_id, (elu.chambre, elu.get_chambre_display()))


def position_parti(parti_id, chambre):
    """
    Place du parti `parti_id` sur l'échiquier de `chambre` (`(code, libellé)`),
    pour _echiquier_elu.html, ou None s'il n'y a aucun élu en mandat.
    """
    spectre = spectre_chambre(chambre)
    if spectre is None:
        return None
    if spectre["sans_groupe"] and spectre["sans_groupe"].pk == parti_id:
        return {"spectre": spectre, "parti": spectre["sans_groupe"], "rang": None}
    for rang, parti in enumerate(spectre["partis"], 1):
        if parti.pk == parti_id:
            return {"spectre": spectre, "parti": parti, "rang": rang}
    return None


# Tableaux de la fiche élu, par onglet : colonnes triables (clé d'URL →
# libellé, champs du plus au moins significatif, sens du premier clic), tri
# par défaut et champs cherchés. Les dates partent du plus récent, les
# textes de A à Z : le premier clic donne l'ordre qu'on attend.
TABLEAUX_FICHE_ELU = {
    "votes": {
        "colonnes": {
            "scrutin": ("Scrutin", ["scrutin__titre"], "asc"),
            "date": ("Date", ["scrutin__date_scrutin", "scrutin_id"], "desc"),
            "position": ("Position", ["position"], "asc"),
        },
        "defaut": ("date", "desc"),
        "recherche": ["scrutin__titre", "scrutin__loi__titre"],
        "objet": ("vote", "votes", "triés"),
        "invite": "Rechercher un scrutin ou une loi",
    },
    "lois": {
        "colonnes": {
            "loi": ("Loi", ["loi__titre"], "asc"),
            "role": ("Rôle", ["role", "loi__titre"], "asc"),
        },
        "defaut": ("loi", "asc"),
        "recherche": ["loi__titre"],
        "objet": ("loi", "lois", "triées"),
        "invite": "Rechercher une loi",
    },
    "historique": {
        "colonnes": {
            "parti": ("Parti", ["parti__nom"], "asc"),
            "sigle": ("Sigle", ["parti__sigle"], "asc"),
            "debut": ("Début", ["date_debut"], "desc"),
            "fin": ("Fin", ["date_fin"], "desc"),
        },
        "defaut": ("debut", "desc"),
        "recherche": ["parti__nom", "parti__sigle"],
        "objet": ("appartenance", "appartenances", "triées"),
        "invite": "Rechercher un parti",
    },
}

# Au-delà, une recherche n'est plus une saisie mais un abus : tronquée.
LONGUEUR_MAX_RECHERCHE = 100


def parametres_tableau(onglet, parametres):
    """
    (tri, ordre, recherche, explicite) validés pour le tableau de `onglet`
    depuis les paramètres d'URL : une colonne ou un ordre inconnus retombent
    sur le tri par défaut, jamais sur une erreur. `explicite` dit si le
    visiteur a lui-même trié ou cherché (pour l'annonce aux lecteurs d'écran).
    """
    tableau = TABLEAUX_FICHE_ELU[onglet]
    recherche = parametres.get("q", "").strip()[:LONGUEUR_MAX_RECHERCHE]
    tri = parametres.get("tri")
    if tri in tableau["colonnes"]:
        ordre = parametres.get("ordre")
        if ordre not in ("asc", "desc"):
            ordre = tableau["colonnes"][tri][2]
        explicite = True
    else:
        tri, ordre = tableau["defaut"]
        explicite = False
    return tri, ordre, recherche, explicite or bool(recherche)


def filtrer_et_trier(queryset, onglet, tri, ordre, recherche):
    """
    `queryset` restreint à `recherche` puis trié. Chaque mot doit figurer dans
    l'un des champs cherchés, sans tenir compte des accents ni de la casse :
    « loi climat » trouve « Loi relative au climat ». Les NULL (fin d'une
    appartenance en cours) passent en tête du plus récent, en queue du plus
    ancien ; la clé primaire départage les égalités, pour une pagination
    stable.
    """
    tableau = TABLEAUX_FICHE_ELU[onglet]
    for mot in recherche.split():
        condition = Q()
        for champ in tableau["recherche"]:
            condition |= Q(**{f"{champ}__sans_accent__icontains": mot})
        queryset = queryset.filter(condition)
    champs = tableau["colonnes"][tri][1]
    if ordre == "desc":
        ordre_sql = [F(champ).desc(nulls_first=True) for champ in champs] + ["-pk"]
    else:
        ordre_sql = [F(champ).asc(nulls_last=True) for champ in champs] + ["pk"]
    return queryset.order_by(*ordre_sql)


def colonnes_tableau(onglet, tri, ordre):
    """En-têtes du tableau de `onglet` : libellé, état de tri (`aria-sort`) et ordre du prochain clic."""
    colonnes = []
    for cle, (libelle, _champs, ordre_initial) in TABLEAUX_FICHE_ELU[onglet]["colonnes"].items():
        active = cle == tri
        suivant = ("asc" if ordre == "desc" else "desc") if active else ordre_initial
        colonnes.append(
            {
                "cle": cle,
                "libelle": libelle,
                "aria_sort": ("ascending" if ordre == "asc" else "descending") if active else None,
                "ordre_suivant": suivant,
                "ordre_suivant_libelle": "croissant" if suivant == "asc" else "décroissant",
            }
        )
    return colonnes


def annonce_resultats(onglet, nombre, tri, ordre, recherche, position="", par_loi=False):
    """
    Phrase lue par les lecteurs d'écran après une recherche, un tri ou un
    filtre (`position` : libellé de la position de vote filtrée). `par_loi` :
    les votes sont présentés par loi.
    """
    singulier, pluriel, accord = TABLEAUX_FICHE_ELU[onglet]["objet"]
    objet = singulier if nombre <= 1 else pluriel
    accord = accord[:-1] if nombre <= 1 else accord
    debut = f"{nombre} {objet}"
    if position:
        debut += f" « {position} »"
    if recherche:
        debut += f" pour « {recherche} »"
    libelle = TABLEAUX_FICHE_ELU[onglet]["colonnes"][tri][0]
    if par_loi and tri == "scrutin":
        libelle = "Titre"
    sens = "croissant" if ordre == "asc" else "décroissant"
    portee = ", regroupés par loi" if par_loi else ""
    return f"{debut}, {accord} par {libelle.lower()}, ordre {sens}{portee}."


def age_en_annees(date_naissance, aujourdhui):
    """Âge révolu à `aujourdhui`, ou None sans date de naissance."""
    if date_naissance is None:
        return None
    anniversaire_passe = (aujourdhui.month, aujourdhui.day) >= (date_naissance.month, date_naissance.day)
    return aujourdhui.year - date_naissance.year - (0 if anniversaire_passe else 1)


# Auteur de la photo officielle, d'après son adresse d'origine : la copie est
# servie par le site, le crédit dit d'où elle vient.
CREDITS_PHOTO = {
    "www.assemblee-nationale.fr": "Assemblée nationale",
    # Mention exigée par l'avis juridique du Parlement européen (sans année :
    # la source n'en donne pas pour la photo).
    "www.europarl.europa.eu": "© Union européenne – Source : Parlement européen",
}


def credit_photo(url_source):
    """Crédit à afficher sous la photo copiée depuis `url_source`, ou ""."""
    return CREDITS_PHOTO.get(urlsplit(url_source).netloc, "") if url_source else ""


@require_GET
def photo_elu(request, slug):
    """
    Copie locale de la photo officielle d'un élu (voir PhotoElu). ETag sur
    l'empreinte du contenu : un navigateur qui l'a déjà reçoit un 304 sans
    les octets ; et un jour de cache, la photo ne changeant qu'aux imports.
    """
    empreinte = (
        PhotoElu.objects.filter(elu__slug=slug).values_list("empreinte", flat=True).first()
    )
    if empreinte is None:
        raise Http404("Pas de photo pour cet élu.")
    etag = f'"{empreinte}"'
    if etag in request.headers.get("If-None-Match", ""):
        reponse = HttpResponseNotModified()
    else:
        photo = PhotoElu.objects.only("contenu", "type_mime").get(elu__slug=slug)
        reponse = HttpResponse(bytes(photo.contenu), content_type=photo.type_mime)
    reponse["ETag"] = etag
    reponse["Cache-Control"] = "public, max-age=86400"
    return reponse


@require_GET
def collaborateurs_elu(request, slug):
    """
    Collaborateurs d'un député en mandat, à la demande : fragment pour htmx,
    page entière sinon. Hors de la fiche et écartée des moteurs de recherche
    (X-Robots-Tag, pas robots.txt qui empêcherait de le lire) : ce sont des
    personnes privées.
    """
    elu = get_object_or_404(Elu, slug=slug, chambre="AN", mandat_en_cours=True)
    collaborateurs = list(elu.collaborateurs.all())
    if not collaborateurs:
        raise Http404("Pas de collaborateur publié pour cet élu.")
    fragment = request.headers.get("HX-Request") == "true"
    reponse = render(
        request,
        "site/_collaborateurs_fragment.html" if fragment else "site/elu_collaborateurs.html",
        {"elu": elu, "collaborateurs": collaborateurs, "fragment": fragment},
    )
    reponse["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    reponse["Cache-Control"] = "no-store"
    patch_vary_headers(reponse, ["HX-Request"])
    return reponse


def groupes_par_type(membres):
    """
    `[(libellé du type, membres)]` des groupes d'études et d'amitié d'un élu,
    responsabilités d'abord puis par libellé. `membres` est trié par libellé.
    """
    resultat = []
    for cle, libelle in GroupeParlementaire.TYPE_CHOICES:
        du_type = [membre for membre in membres if membre.groupe.type == cle]
        if du_type:
            du_type.sort(key=lambda membre: membre.qualite.lower() in ("", "membre"))
            if len(du_type) > 1:
                libelle = libelle.replace("Groupe", "Groupes", 1)
            resultat.append((libelle, du_type))
    return resultat


class EluDetailView(DetailView):
    model = Elu
    context_object_name = "elu"
    template_name = "site/elu_detail.html"

    # Un député peut avoir voté sur des milliers de scrutins.
    VOTES_PAR_PAGE = 50

    # Le premier est l'onglet par défaut, servi sans paramètre : l'URL nue de
    # la fiche (sa canonique) montre les votes, cœur du site.
    # (clé, libellé, unité au singulier, au pluriel) : l'unité donne au nombre
    # affiché son sens pour un lecteur d'écran (« Lois, 3 lois »), là où le
    # badge seul se lit « Lois 3 ».
    ONGLETS = [
        ("votes", "Votes", "vote", "votes"),
        ("lois", "Lois", "loi", "lois"),
        ("historique", "Historique politique", "appartenance", "appartenances"),
    ]

    def _position_filtree(self, onglet):
        """Position de vote demandée en URL, ou "" (inconnue, ou autre onglet que les votes)."""
        position = self.request.GET.get("position")
        return position if onglet == "votes" and position in dict(Vote.POSITION_CHOICES) else ""

    def _url_position(self, onglet, position):
        """
        Adresse filtrant les votes sur `position` ("" : sans filtre) ; garde
        tri et recherche des votes, pas ceux d'un autre onglet.
        """
        parametres = self.request.GET.copy() if onglet == "votes" else QueryDict(mutable=True)
        parametres.pop("page", None)
        parametres.pop("position", None)
        if position:
            parametres["position"] = position
        requete = parametres.urlencode()
        return f"{self.request.path}{'?' if requete else ''}{requete}#fiche-elu-sections"

    def _onglet_actif(self):
        onglet = self.request.GET.get("onglet")
        return onglet if onglet in {o[0] for o in self.ONGLETS} else self.ONGLETS[0][0]

    def get_queryset(self):
        # Pas de prefetch des votes : ils sont paginés dans get_context_data.
        return (
            super()
            .get_queryset()
            .prefetch_related("appartenances__parti", "roles_lois__loi")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        onglet_actif = self._onglet_actif()
        context["onglet_actif"] = onglet_actif
        # Seul l'onglet affiché interroge sa table : la page des votes est la
        # plus coûteuse, inutile de la paginer pour montrer l'historique. Tri
        # et recherche côté serveur : les votes sont paginés, un tri dans le
        # navigateur n'aurait trié que la page affichée.
        tri, ordre, recherche, explicite = parametres_tableau(onglet_actif, self.request.GET)
        position = self._position_filtree(onglet_actif)
        par_loi = onglet_actif == "votes" and self.request.GET.get("vue") != "liste"
        # Une loi porte plusieurs positions : la trier par position n'a pas de sens.
        if par_loi and tri == "position":
            tri, ordre = TABLEAUX_FICHE_ELU["votes"]["defaut"]
        loi_filtree = None
        if onglet_actif == "votes":
            lignes = self.object.votes.select_related("scrutin", "scrutin__loi")
            if not par_loi:
                loi_filtree = Loi.objects.filter(slug=self.request.GET.get("loi", "")).first()
            if loi_filtree:
                lignes = lignes.filter(scrutin__loi=loi_filtree)
            if position:
                lignes = lignes.filter(position=position)
        elif onglet_actif == "lois":
            lignes = self.object.roles_lois.select_related("loi")
        else:
            lignes = self.object.appartenances.select_related("parti")
        lignes = filtrer_et_trier(lignes, onglet_actif, tri, ordre, recherche)
        if onglet_actif == "votes":
            numero = self.request.GET.get("page")
            if par_loi:
                page_obj = page_de_dossiers(lignes, tri, ordre, numero)
                nombre_resultats = lignes.count()
            else:
                page_obj = Paginator(lignes, self.VOTES_PAR_PAGE).get_page(numero)
                nombre_resultats = page_obj.paginator.count
            context["page_obj"] = page_obj
            context["is_paginated"] = page_obj.has_other_pages()
            context["lignes"] = page_obj.object_list
        else:
            context["lignes"] = list(lignes)
            nombre_resultats = len(context["lignes"])
        context["recherche"], context["par_loi"] = recherche, par_loi
        context["loi_filtree"] = loi_filtree
        libelle_position = dict(Vote.POSITION_CHOICES).get(position, "")
        context["position_filtree"], context["position_libelle"] = position, libelle_position
        context["tri_explicite"] = "tri" in self.request.GET and tri == self.request.GET.get("tri")
        context["tri"], context["ordre"] = tri, ordre
        context["colonnes"] = colonnes_tableau(onglet_actif, tri, ordre)
        context["invite_recherche"] = TABLEAUX_FICHE_ELU[onglet_actif]["invite"]
        context["nombre_resultats"] = nombre_resultats
        context["annonce"] = (
            annonce_resultats(onglet_actif, nombre_resultats, tri, ordre, recherche, libelle_position, par_loi)
            if explicite or position or loi_filtree
            else ""
        )
        context["position_echiquier"] = position_echiquier(self.object)
        context["age"] = age_en_annees(self.object.date_naissance, date.today())
        context["commissions"] = list(self.object.commissions.select_related("commission"))
        groupes = list(self.object.groupes.select_related("groupe"))
        # Seuls les organes de l'AN ont une page déductible de leur identifiant.
        for membre in context["commissions"]:
            if membre.commission.chambre == "AN":
                membre.url = an.url_organe(membre.commission.identifiant_source)
        for membre in groupes:
            membre.url = an.url_organe(membre.groupe.identifiant_source)
        context["nombre_groupes"] = len(groupes)
        context["groupes"] = groupes_par_type(groupes)
        ordre_echelons = [cle for cle, _ in ECHELON_CHOICES]
        context["mandats_locaux"] = sorted(
            self.object.mandats_locaux.all(), key=lambda m: (ordre_echelons.index(m.echelon), m.lieu)
        )
        context["date_rne"] = max((m.derniere_vue_le for m in context["mandats_locaux"]), default=None)
        context["nombre_collaborateurs"] = (
            self.object.collaborateurs.count() if self.object.mandat_en_cours else 0
        )
        # Existence seule : les octets de l'image ne sont lus que par photo_elu.
        context["a_photo"] = PhotoElu.objects.filter(elu=self.object).exists()
        context["credit_photo"] = credit_photo(self.object.url_photo_source)
        # Page officielle de l'élu sur le site de sa chambre, quand son
        # adresse se déduit de l'identifiant (AN seulement).
        if self.object.chambre == "AN":
            context["url_fiche_officielle"] = an.url_fiche_depute(self.object.identifiant_source)
            context["libelle_fiche_officielle"] = "Fiche AN officielle"

        # Répartition sur tous les votes de l'élu, pas seulement la page affichée.
        compteur_par_position = dict(
            self.object.votes.values_list("position").annotate(total=Count("id"))
        )
        context["stats_votes"] = {
            "total": sum(compteur_par_position.values()),
            "pour": compteur_par_position.get(Vote.POSITION_POUR, 0),
            "contre": compteur_par_position.get(Vote.POSITION_CONTRE, 0),
            "abstention": compteur_par_position.get(Vote.POSITION_ABSTENTION, 0),
            "absent": compteur_par_position.get(Vote.POSITION_ABSENT, 0),
        }
        libelles = dict(Vote.POSITION_CHOICES)
        libelles[Vote.POSITION_ABSENT] = (
            "Absent (déduit)" if self.object.chambre == "UE" else "Absent (officiel)"
        )
        context["repartition"] = [
            {
                "cle": cle.lower(),
                "libelle": libelle,
                "nombre": compteur_par_position.get(cle, 0),
                "active": cle == position,
                # Recliquer la position choisie retire le filtre.
                "url": self._url_position(onglet_actif, "" if cle == position else cle),
            }
            for cle, libelle in libelles.items()
        ]
        # Même répartition sur la période en cours, en face du bilan. UE : une
        # seule mandature importée, tous ses votes sont ceux de la période.
        votes_periode = self.object.votes.all()
        if self.object.chambre == "AN":
            votes_periode = votes_periode.filter(filtre_legislature_an(an.LEGISLATURE, chemin="scrutin__"))
        elif self.object.chambre == "SENAT":
            votes_periode = votes_periode.filter(scrutin__date_scrutin__gte=sn.DEBUT_TRIENNAT_COURANT)
        compteur_periode = dict(votes_periode.values_list("position").annotate(total=Count("id")))
        context["total_periode"] = sum(compteur_periode.values())
        context["periode_seule"] = context["total_periode"] == context["stats_votes"]["total"]
        # Calcul en SQL sur tous les votes du groupe : mis en cache par élu.
        context["accords_groupe"], context["comparables_groupe"] = memoiser(
            f"elus:accord_groupe:{self.object.pk}", lambda: accord_groupe(self.object)
        )
        context["repartition_periode"] = [
            {"cle": cle.lower(), "libelle": libelle, "nombre": compteur_periode.get(cle, 0)}
            for cle, libelle in libelles.items()
        ]
        # Présence AN : déduite par complément des absences (voir presence.py).
        absent_deduit_an, scrutins_eligibles_an = _absences_deduites_an(self.object)
        presence_deduit_an = scrutins_eligibles_an - absent_deduit_an
        context["scrutins_eligibles_an"] = scrutins_eligibles_an
        context["presence_deduit_an"] = presence_deduit_an
        context["taux_presence_an"] = (
            presence_deduit_an / scrutins_eligibles_an * 100 if scrutins_eligibles_an else None
        )
        taux_absence_moyen_an = (
            memoiser("elus:absence_moyenne_an", _taux_absence_moyen_an)
            if self.object.chambre == "AN"
            else None
        )
        context["taux_presence_moyen_an"] = (
            100 - taux_absence_moyen_an if taux_absence_moyen_an is not None else None
        )
        presents_solennels, solennels_an = _participation_solennels_an(self.object)
        context["presents_solennels_an"] = presents_solennels
        context["solennels_an"] = solennels_an
        context["taux_solennels_an"] = (
            presents_solennels / solennels_an * 100 if solennels_an else None
        )
        absence_moyenne_solennels = (
            memoiser(
                "elus:absence_moyenne_an_solennels",
                lambda: _taux_absence_moyen_an(Scrutin.TYPES_SOLENNELS),
            )
            if solennels_an
            else None
        )
        context["taux_solennels_moyen_an"] = (
            100 - absence_moyenne_solennels if absence_moyenne_solennels is not None else None
        )
        # Titre « Focus <N>e législature », sans numéro figé dans le gabarit.
        context["legislature_an_courante"] = an.LEGISLATURE

        # Parlement européen : l'absence est déjà enregistrée à l'import (un Vote
        # par scrutin de la mandature pour chaque élu en mandat), les totaux
        # de stats_votes suffisent. Encart séparé, comme pour l'AN, même s'il
        # montre les mêmes chiffres tant qu'une seule mandature est importée.
        if self.object.chambre == "UE":
            context["mandature_ue_courante"] = pe.MANDATURE
            context["scrutins_eligibles_ue"] = context["stats_votes"]["total"]
            context["taux_presence_ue"] = (
                (context["stats_votes"]["total"] - context["stats_votes"]["absent"])
                / context["stats_votes"]["total"]
                * 100
                if context["stats_votes"]["total"]
                else None
            )
            context["taux_presence_moyen_ue"] = memoiser(
                "elus:presence_moyenne_ue", _taux_presence_moyen_ue
            )

        # Sénat : pas de législature, mais un renouvellement par moitié tous
        # les trois ans ; l'encart couvre le triennat en cours. L'absence y est
        # une donnée officielle.
        if self.object.chambre == "SENAT":
            votes_triennat = self.object.votes.filter(
                scrutin__date_scrutin__gte=sn.DEBUT_TRIENNAT_COURANT
            )
            total_triennat = votes_triennat.count()
            absent_triennat = votes_triennat.filter(position=Vote.POSITION_ABSENT).count()
            context["scrutins_eligibles_senat"] = total_triennat
            context["debut_triennat_senat"] = sn.DEBUT_TRIENNAT_COURANT
            context["taux_presence_senat"] = (
                (total_triennat - absent_triennat) / total_triennat * 100
                if total_triennat
                else None
            )
            context["taux_presence_moyen_senat"] = memoiser(
                "elus:presence_moyenne_senat", _taux_presence_moyen_senat
            )

        # Le nombre dans chaque onglet dit ce qu'il contient sans l'ouvrir. Un
        # onglet vide est masqué, sauf s'il est ouvert par son URL.
        nombres = {
            "votes": context["stats_votes"]["total"],
            "lois": len(self.object.roles_lois.all()),
            "historique": len(self.object.appartenances.all()),
        }
        context["total_onglet"] = nombres[onglet_actif]
        context["onglets"] = [
            {
                "cle": cle,
                "libelle": libelle,
                "nombre": nombres[cle],
                "unite": singulier if nombres[cle] <= 1 else pluriel,
                "url": self.request.path if cle == self.ONGLETS[0][0] else f"?onglet={cle}",
            }
            for cle, libelle, singulier, pluriel in self.ONGLETS
            if nombres[cle] or cle == onglet_actif
        ]
        context["onglet_actif_libelle"] = next(
            o["libelle"] for o in context["onglets"] if o["cle"] == onglet_actif
        )
        # Après un changement d'onglet ou de page par htmx, le bloc remplacé
        # emporte le lien qui avait le focus : le titre de la section le
        # reprend (`autofocus`), sinon un visiteur au clavier repartait du haut
        # de la page. Pas quand la requête vient d'un élément identifié
        # (`HX-Trigger` : champ de recherche, en-tête de tri) : htmx lui rend
        # déjà le focus, le lui reprendre interromprait la saisie. Au
        # chargement complet, la page garde son ordre naturel.
        context["focus_section"] = self.request.headers.get(
            "HX-Request"
        ) == "true" and not self.request.headers.get("HX-Trigger")
        return context


class EluTerritorialDetailView(DetailView):
    model = EluTerritorial
    context_object_name = "elu"
    template_name = "site/elu_territorial_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("collectivite", "elu")
