"""« Trouver mes élus » : recherche par adresse, par point de la carte ou par pays."""
from django.contrib.gis.db.models.functions import Envelope
from django.contrib.gis.geos import Point
from django.shortcuts import render
from django.views.generic import TemplateView, View
import requests

from apps.circonscriptions.models import Circonscription, PaysFrancaisEtranger
from apps.elus.models import Elu
from apps.elus_territoriaux.models import (
    CommuneReferentiel,
    ECHELON_COMMUNE,
    ECHELON_DEPARTEMENT,
    ECHELON_EPCI,
    ECHELON_REGION,
    EluTerritorial,
)
from apps.territoires.models import Commune, Departement, Region
from integrations import geocodage

from .carte import MODELES_PAR_NIVEAU_CARTE, NIVEAUX_CARTE, NIVEAUX_CARTE_LIBELLES, NIVEAUX_PUCES_CARTE, NIVEAU_CARTE_DEFAUT, _elus_territoire, _libelle_territoire, _noms_departement_par_code
from .commun import _rang_fonction, logger


class RechercheCirconscriptionView(TemplateView):
    """
    Page « Trouver mes élus » : recherche d'adresse et carte cliquable. Avec
    JavaScript, tout passe par les fragments htmx ci-dessous ; sans, cette
    vue traite elle-même la recherche (`?q=`) et le résultat choisi
    (`?lat=&lon=` ou `?niveau=&code=`), pour que la page reste utilisable.
    Seule la carte n'a pas de repli.
    """

    template_name = "site/recherche_circonscription.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pays_francais_etranger"] = PaysFrancaisEtranger.objects.noms_tries()

        context["niveaux_carte"] = NIVEAUX_CARTE
        context["niveau_carte_defaut"] = NIVEAU_CARTE_DEFAUT
        context["niveaux_puces_carte"] = NIVEAUX_PUCES_CARTE

        q = self.request.GET.get("q", "").strip()
        if q:
            # Même traitement que RechercheTerritoireView, sans htmx.
            suggestions, indisponible, territoires = [], False, None
            try:
                suggestions = geocodage.rechercher_adresse(q)
            except requests.RequestException as exc:
                logger.warning("RechercheCirconscriptionView: géocodage indisponible (%s)", exc)
                indisponible = True
            territoires = _territoires_depuis_saisie(q)
            suggestions = _adresses_pertinentes(territoires, suggestions)
            context["suggestions"] = suggestions
            context["indisponible"] = indisponible
            context["territoires"] = territoires
            context["recherche"] = q

        # Sans JavaScript : résultat choisi par le lien d'une suggestion.
        lat, lon = self.request.GET.get("lat"), self.request.GET.get("lon")
        if lat and lon:
            try:
                context.update(contexte_resolution_point(self.request, float(lat), float(lon)))
            except ValueError:
                context["erreur"] = "Coordonnées invalides."
            context["resultat_point"] = True
        else:
            niveau = self.request.GET.get("niveau", "")
            code = self.request.GET.get("code", "").strip()
            if code and niveau in MODELES_PAR_NIVEAU_CARTE:
                try:
                    territoire = MODELES_PAR_NIVEAU_CARTE[niveau].objects.get(code=code)
                except MODELES_PAR_NIVEAU_CARTE[niveau].DoesNotExist:
                    pass
                else:
                    context.update(_elus_territoire(niveau, territoire))
                    # Mêmes clés, au premier niveau, que TerritoireElusView :
                    # le fragment est partagé.
                    context["libelle"] = _libelle_territoire(territoire, niveau)
                    context["libelle_niveau"] = NIVEAUX_CARTE_LIBELLES[niveau]
                    context["est_fiche_territoire"] = True
                    context["resultat_point"] = True
        return context


class RechercheTerritoireView(View):
    """
    Fragment htmx des suggestions pour la saisie, par groupe : communes,
    départements et régions (nos tables), puis adresses (géocodage de
    l'IGN, qui ignore départements et régions). Un territoire ouvre sa fiche,
    une adresse la résolution au point.

    Géocodage indisponible : un message en HTTP 200, car htmx n'affiche pas
    une réponse d'erreur ; les territoires, eux, restent proposés.
    """

    def get(self, request):
        q = request.GET.get("q", "").strip()
        territoires = {"communes": [], "departements": [], "regions": [], "codes_departement": set()}
        suggestions, indisponible = [], False
        if q:
            territoires = _territoires_depuis_saisie(q)
            try:
                suggestions = _adresses_pertinentes(
                    territoires, geocodage.rechercher_adresse(q)
                )
            except requests.RequestException as exc:
                logger.warning("RechercheTerritoireView: géocodage indisponible (%s)", exc)
                indisponible = True
        return render(
            request,
            "site/_adresse_suggestions_fragment.html",
            {
                "suggestions": suggestions,
                "territoires": territoires,
                "indisponible": indisponible,
                "recherche": q,
            },
        )


_MAX_SUGGESTIONS_TERRITOIRE = 5


def _territoires_depuis_saisie(q):
    """
    Communes, départements et régions dont le nom commence par la saisie,
    sans accent ni casse (« grand est » trouve « Grand Est »). Le préfixe
    plutôt que le contenu : « Strasbourg » ne doit pas remonter toutes les
    communes qui contiennent le mot. Renvoie aussi les codes des départements
    concernés, pour filtrer les adresses (_adresses_pertinentes).
    """
    if len(q) < 2:
        return {"communes": [], "departements": [], "regions": []}

    correspondances = {}
    for groupe, modele in (
        ("communes", Commune),
        ("departements", Departement),
        ("regions", Region),
    ):
        correspondances[groupe] = [
            {
                "code": territoire["code"],
                "nom": territoire["nom"],
                # Emprise « ouest,sud,est,nord » : la carte s'y recentre.
                "emprise": (
                    ",".join(f"{v:.5f}" for v in territoire["enveloppe"].extent)
                    if territoire["enveloppe"]
                    else ""
                ),
            }
            for territoire in modele.objects.filter(nom__sans_accent__istartswith=q)
            .annotate(enveloppe=Envelope("geometrie"))
            .order_by("nom")
            .values("code", "nom", "enveloppe")[:_MAX_SUGGESTIONS_TERRITOIRE]
        ]

    codes = {t["code"] for t in correspondances["departements"]}
    if correspondances["communes"]:
        codes |= set(
            Commune.objects.filter(
                code__in=[t["code"] for t in correspondances["communes"]]
            ).values_list("departement_code", flat=True)
        )
    if correspondances["regions"]:
        codes |= set(
            Departement.objects.filter(
                region_code__in=[t["code"] for t in correspondances["regions"]]
            ).values_list("code", flat=True)
        )
    correspondances["codes_departement"] = codes
    return correspondances


def _adresses_pertinentes(territoires, suggestions):
    """
    Écarte les adresses hors des départements des territoires trouvés : sans
    cela, « Grand Est » proposerait une rue homonyme en Haute-Savoie. Le
    département se lit en tête de `properties.context` de l'IGN. Sans
    territoire trouvé (code postal, adresse), rien n'est écarté.
    """
    codes = territoires.get("codes_departement") or set()
    if not codes:
        return suggestions
    retenues = []
    for suggestion in suggestions:
        contexte = (suggestion.get("properties") or {}).get("context") or ""
        code_departement = contexte.split(",")[0].strip()
        if not code_departement or code_departement in codes:
            retenues.append(suggestion)
    return retenues


def _elus_nationaux(departement_nom, numero, departement_senat):
    """
    Députés de la circonscription et sénateurs de `departement_senat`,
    actuels et anciens séparés : un même siège a eu plusieurs titulaires au
    fil des législatures importées.
    """
    base_deputes = Elu.objects.filter(
        chambre="AN", departement_nom=departement_nom, numero_circonscription=numero
    ).prefetch_related("appartenances__parti")
    base_senateurs = Elu.objects.filter(
        chambre="SENAT", departement_nom=departement_senat
    ).prefetch_related("appartenances__parti")
    deputes_anciens = base_deputes.filter(mandat_en_cours=False).order_by("-date_fin_mandat")
    senateurs_anciens = base_senateurs.filter(mandat_en_cours=False).order_by(
        "-date_fin_mandat"
    )
    return {
        "deputes": base_deputes.filter(mandat_en_cours=True),
        "deputes_anciens": deputes_anciens,
        "senateurs": base_senateurs.filter(mandat_en_cours=True),
        "senateurs_anciens": senateurs_anciens,
        "nombre_anciens": deputes_anciens.count() + senateurs_anciens.count(),
    }


class RechercheParPointView(View):
    """
    Fragment htmx des élus d'un point (`lat`/`lon`), clic sur la carte ou
    adresse choisie : voir contexte_resolution_point. Les eurodéputés, élus
    sur une liste nationale, n'en font pas partie.
    """

    def get(self, request):
        try:
            lat = float(request.GET["lat"])
            lon = float(request.GET["lon"])
        except (KeyError, ValueError):
            return render(
                request,
                "site/_circonscription_resultat_fragment.html",
                {"erreur": "Coordonnées invalides."},
            )
        return render(
            request,
            "site/_circonscription_resultat_fragment.html",
            contexte_resolution_point(request, lat, lon),
        )



class RechercheParPaysView(View):
    """
    Fragment htmx des élus nationaux d'un Français de l'étranger, d'après son
    pays de résidence : ces circonscriptions n'ont pas de contours, la carte
    ne peut pas les résoudre. Pas d'élus locaux à l'étranger.
    """

    def get(self, request):
        pays = (
            PaysFrancaisEtranger.objects.select_related("circonscription")
            .filter(nom=request.GET.get("pays", ""))
            .first()
        )
        if pays is None:
            return render(
                request,
                "site/_circonscription_resultat_fragment.html",
                {"erreur": "Pays inconnu : choisissez-le dans la liste."},
            )
        circonscription = pays.circonscription
        return render(
            request,
            "site/_circonscription_resultat_fragment.html",
            {
                "circonscription": f"{pays.nom} : {circonscription}",
                **_elus_nationaux(
                    circonscription.departement_nom,
                    circonscription.numero,
                    circonscription.departement_nom,
                ),
            },
        )


def contexte_resolution_point(request, lat, lon):
    """
    Élus d'un point : circonscription, député et sénateurs, puis conseils
    municipal, communautaire, départemental et régional de sa commune.
    Partagé par la version htmx et la version sans JavaScript. Un géocodage
    inverse indisponible n'efface que les élus locaux.
    """
    point = Point(lon, lat, srid=4326)
    circonscription = Circonscription.objects.depuis_point(point)
    if circonscription is not None:
        # Territoire sénatorial plutôt que département : à Saint-Barthélemy et
        # Saint-Martin, chaque île élit son sénateur.
        elus_nationaux = _elus_nationaux(
            circonscription.departement_nom,
            circonscription.numero,
            circonscription.territoire_senatorial(point),
        )
    else:
        elus_nationaux = {
            "deputes": [], "deputes_anciens": [], "senateurs": [], "senateurs_anciens": [],
            "nombre_anciens": 0,
        }

    conseil_municipal = []
    conseillers_epci = []
    conseillers_departementaux = []
    conseillers_regionaux = []
    mon_canton_code = None
    commune = None
    commune_departement = ""
    commune_code = _commune_code(request, lat, lon)
    if commune_code:
        # Commune et département affichés, pour que le visiteur sache où il a
        # cliqué.
        commune = Commune.objects.filter(code=commune_code).first()
        if commune is not None:
            noms = _noms_departement_par_code({commune.departement_code}).get(
                commune.departement_code, set()
            )
            commune_departement = next(iter(sorted(noms)), "")
        # Pas d'anciens élus locaux : le RNE ne publie que les mandats en cours.
        conseil_municipal = sorted(
            EluTerritorial.objects.filter(echelon=ECHELON_COMMUNE, commune_code=commune_code),
            key=_rang_fonction,
        )
        # Tout le conseil communautaire, pas seulement les délégués de la
        # commune : son président et ses vice-présidents viennent souvent
        # d'autres communes. L'EPCI se trouve par un délégué de la commune.
        epci_siren = (
            EluTerritorial.objects.filter(echelon=ECHELON_EPCI, commune_code=commune_code)
            .values_list("epci_siren", flat=True)
            .first()
        )
        if epci_siren:
            conseillers_epci = sorted(
                EluTerritorial.objects.filter(echelon=ECHELON_EPCI, epci_siren=epci_siren),
                key=_rang_fonction,
            )

        # Tout le conseil départemental aussi ; le gabarit distingue les élus
        # du canton (« Mon canton ») sans filtrer la liste.
        referentiel = CommuneReferentiel.objects.filter(commune_code=commune_code).first()
        if referentiel is not None:
            conseillers_departementaux = sorted(
                EluTerritorial.objects.filter(
                    echelon=ECHELON_DEPARTEMENT, departement_code=referentiel.departement_code
                ),
                key=_rang_fonction,
            )
            mon_canton_code = referentiel.canton_code
            conseillers_regionaux = sorted(
                EluTerritorial.objects.filter(
                    echelon=ECHELON_REGION, region_code=referentiel.region_code
                ),
                key=_rang_fonction,
            )

    return {
        "circonscription": circonscription,
        **elus_nationaux,
        "conseil_municipal": conseil_municipal,
        "conseillers_epci": conseillers_epci,
        "conseillers_departementaux": conseillers_departementaux,
        "conseillers_regionaux": conseillers_regionaux,
        # Pastilles « Ma commune » et « Mon canton » dans les conseils complets.
        "commune_code": commune_code,
        "commune": commune,
        "commune_departement": commune_departement,
        "mon_canton_code": mon_canton_code,
    }


def _commune_code(request, lat, lon):
    """
    Code INSEE de la commune du point, ou None. Reprend le `citycode` d'une
    adresse choisie, sinon le déduit par géocodage inverse ; une erreur
    réseau donne None, sans exception.
    """
    citycode = request.GET.get("citycode", "").strip()
    if citycode:
        return citycode
    try:
        return geocodage.commune_depuis_point(lat, lon)
    except requests.RequestException as exc:
        logger.warning("Résolution d'un point: géocodage inverse indisponible (%s)", exc)
        return None
