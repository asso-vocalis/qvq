"""
Tests des vues de `apps.site`.

Pas d'accès base (SimpleTestCase + mock de l'ORM) : le rôle applicatif `qvq`
n'a pas le privilège CREATEDB, seul requis par un `TestCase` qui crée sa base
de test (même contrainte que `apps.elus.tests` et `apps.votes.tests`, voir
`apps.votes.tasks._importer_senateur_ancien_a_la_volee`). Ce qui est testé ici
est donc la **logique de requête** des pages de liste — les règles de filtrage
et le choix du gabarit selon l'en-tête `HX-Request`, les deux contrats dont
dépend l'interactivité htmx du front — et non le HTML rendu, qui ne peut pas
l'être sans base.

Ce que ces tests ne couvrent pas : le rendu effectif des fragments (sauf
celui des suggestions d'adresses, qui ne lit pas la base), les liens
de pagination, les pages de détail. Lever cette limite suppose un rôle
PostgreSQL de test avec CREATEDB (le rôle applicatif `qvq` reste sans droits
d'administration de la base, cf. docs/architecture.md).
"""

import json
import re
from unittest import mock

import requests
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, override_settings

from apps.circonscriptions.models import Circonscription, PaysFrancaisEtranger
from apps.elus.models import Elu
from apps.elus_territoriaux.models import ECHELON_COMMUNE, EluTerritorial

from apps.territoires.models import Commune, Region
from apps.territoires.tasks import (
    _colorer,
    _dominant,
    _rattachement_par_centroide,
    _sieges_par_parti,
    circonscriptions_par_commune,
)

from .views.carte import (
    ContoursTerritoiresView,
    MODELES_PAR_NIVEAU_CARTE,
    NIVEAUX_CARTE,
    NIVEAUX_CARTE_LIBELLES,
    NIVEAU_CARTE_DEFAUT,
    TerritoireElusView,
    TerritoiresLegendeView,
    _TABLES_PAR_NIVEAU,
    _tolerance,
)
from .views.elus import EluListView, _filtre_nom_prenom
from .views.lois import LoiDetailView
from .views.recherche import RechercheCirconscriptionView, RechercheParPaysView, RechercheTerritoireView
from .views.scrutins import ScrutinListView, _sessions_senat_couvertes


class QuerysetFactice:
    """Faux queryset qui enregistre les conditions et se renvoie lui-même.

    Reproduit le chaînage réel (`queryset.filter(...).filter(...)`), là où un
    `Mock` le ferait mal : chaque appel sur le mock renvoyé est un *autre* mock,
    et la condition qu'on veut vérifier disparaît au fil de la chaîne.
    """

    def __init__(self):
        self.conditions = []

    def filter(self, condition):
        self.conditions.append(condition)
        return self


class FiltreNomPrenomTests(SimpleTestCase):
    def test_cherche_sur_le_nom_ou_le_prenom_sans_accent(self):
        queryset = QuerysetFactice()

        _filtre_nom_prenom(queryset, "melenchon")

        # `unaccent` : "melenchon" doit trouver "Mélenchon". `OR` : le mot
        # cherché peut être le nom OU le prénom (cf. commentaire de la fonction).
        condition = queryset.conditions[0]
        self.assertEqual(condition.connector, "OR")
        self.assertEqual(
            condition.children,
            [
                ("nom__sans_accent__icontains", "melenchon"),
                ("prenom__sans_accent__icontains", "melenchon"),
            ],
        )

    def test_un_filtre_par_mot_independant_de_lordre(self):
        queryset = QuerysetFactice()

        _filtre_nom_prenom(queryset, "Dupont Jean")

        # Deux mots = deux conditions enchaînées (donc un ET entre elles) :
        # "Dupont Jean" et "Jean Dupont" doivent tomber sur le même élu.
        self.assertEqual(len(queryset.conditions), 2)
        self.assertEqual(
            [condition.children[0] for condition in queryset.conditions],
            [
                ("nom__sans_accent__icontains", "Dupont"),
                ("nom__sans_accent__icontains", "Jean"),
            ],
        )

    def test_recherche_vide_ne_filtre_pas(self):
        queryset = QuerysetFactice()

        self.assertIs(_filtre_nom_prenom(queryset, "   "), queryset)
        self.assertEqual(queryset.conditions, [])


class EluListQuerysetTests(SimpleTestCase):
    """Règles de filtrage de /elus/ : ce que le visiteur voit réellement."""

    def setUp(self):
        self.factory = RequestFactory()

    def _vue(self, params):
        vue = EluListView()
        vue.request = self.factory.get("/elus/", params)
        return vue, vue.get_queryset()

    @mock.patch.object(Elu, "objects")
    def test_filtre_par_chambre(self, objets):
        self._vue({"chambre": "SENAT"})

        objets.all.return_value.filter.assert_any_call(chambre="SENAT")

    @mock.patch.object(Elu, "objects")
    def test_chambre_hors_liste_ignoree(self, objets):
        # Une valeur hors de la liste des chambres (lien forgé, vieux paramètre
        # d'URL) ne doit pas restreindre la liste à zéro résultat.
        self._vue({"chambre": "PARLEMENT_FICTIF"})

        for appel in objets.all.return_value.filter.call_args_list:
            self.assertNotIn("chambre", appel.kwargs)

    @mock.patch.object(Elu, "objects")
    def test_actuels_par_defaut(self, objets):
        # Sans filtre, la liste ne montre que les élus en mandat : sinon elle
        # se remplit majoritairement d'anciens élus (cf. _queryset_nationale).
        self._vue({})

        objets.all.return_value.filter.assert_any_call(mandat_en_cours=True)

    @mock.patch.object(Elu, "objects")
    def test_statut_anciens(self, objets):
        self._vue({"statut": "anciens"})

        objets.all.return_value.filter.assert_any_call(mandat_en_cours=False)

    @mock.patch.object(Elu, "objects")
    def test_statut_tous_ne_filtre_pas_sur_le_mandat(self, objets):
        self._vue({"statut": "tous"})

        for appel in objets.all.return_value.filter.call_args_list:
            self.assertNotIn("mandat_en_cours", appel.kwargs)

    @mock.patch.object(Elu, "objects")
    def test_recherche_par_nom(self, objets):
        self._vue({"q": "dupont"})

        # La recherche arrive après le filtre de mandat, donc sur le queryset
        # déjà filtré : c'est ce maillon qu'il faut interroger.
        condition = objets.all.return_value.filter.return_value.filter.call_args.args[0]
        self.assertEqual(condition.connector, "OR")
        self.assertEqual(
            condition.children,
            [
                ("nom__sans_accent__icontains", "dupont"),
                ("prenom__sans_accent__icontains", "dupont"),
                ("departement_nom__sans_accent__icontains", "dupont"),
                ("circonscription__sans_accent__icontains", "dupont"),
            ],
        )

    @mock.patch.object(Elu, "objects")
    def test_tri_et_taille_de_page_hors_liste_ignores(self, objets):
        vue, _ = self._vue({"tri": "fictif", "par_page": "100000"})

        self.assertEqual(vue.tri, "nom")
        self.assertEqual(vue.get_paginate_by(None), 50)
        vue, _ = self._vue({"tri": "territoire", "ordre": "desc", "par_page": "20"})
        self.assertEqual((vue.tri, vue.ordre, vue.get_paginate_by(None)), ("territoire", "desc", 20))

    @mock.patch.object(EluTerritorial, "objects")
    def test_territorial_sans_lieu_ne_requete_rien(self, objets):
        # ~580 000 élus locaux : sans lieu ni recherche, la vue ne doit lancer
        # aucune requête et afficher une invite plutôt qu'un "aucun élu".
        vue, queryset = self._vue({"echelon": ECHELON_COMMUNE})

        self.assertIs(queryset, objets.none.return_value)
        objets.none.assert_called_once_with()
        objets.filter.assert_not_called()
        self.assertTrue(vue.recherche_territoriale_vide)

    @mock.patch.object(EluTerritorial, "objects")
    def test_territorial_avec_lieu_filtre_sur_le_champ_de_l_echelon(self, objets):
        vue, _ = self._vue({"echelon": ECHELON_COMMUNE, "lieu": "Montpellier"})

        self.assertFalse(vue.recherche_territoriale_vide)
        objets.filter.assert_called_once_with(echelon=ECHELON_COMMUNE)
        # `commune_nom` et non `departement_nom` : chaque échelon a son champ
        # (voir CHAMP_LIEU_PAR_ECHELON_TERRITORIAL).
        objets.filter.return_value.filter.assert_any_call(
            commune_nom__sans_accent__icontains="Montpellier"
        )


class TemplateFragmentHtmxTests(SimpleTestCase):
    """Contrat htmx : une requête htmx ne doit jamais recevoir la page entière.

    Les filtres des pages de liste, mais aussi la pagination (liens `data-hx-boost`,
    voir `_elu_liste_fragment.html`) échangent le fragment renvoyé dans la page :
    si la vue répondait la page complète, le HTML s'imbriquerait dans lui-même
    à chaque changement de filtre ou de page.
    """

    def test_requete_htmx_rend_le_fragment(self):
        vue = EluListView()
        vue.request = RequestFactory().get("/elus/", HTTP_HX_REQUEST="true")

        self.assertEqual(vue.get_template_names(), ["site/_elu_liste_fragment.html"])

    def test_pagination_des_scrutins_d_une_loi_rend_le_fragment(self):
        vue = LoiDetailView()
        vue.request = RequestFactory().get("/lois/x/", {"page": "2"}, HTTP_HX_REQUEST="true")

        self.assertEqual(vue.get_template_names(), ["site/_loi_scrutins_fragment.html"])

    def test_restauration_d_historique_htmx_rend_la_page_entiere(self):
        vue = LoiDetailView()
        vue.request = RequestFactory().get(
            "/lois/x/",
            {"page": "2"},
            HTTP_HX_REQUEST="true",
            HTTP_HX_HISTORY_RESTORE_REQUEST="true",
        )

        self.assertEqual(vue.get_template_names(), ["site/loi_detail.html"])


class RechercheAdresseIndisponibleTests(SimpleTestCase):
    """Une panne du géocodage IGN s'affiche comme un message, pas une erreur 500.

    htmx 2 n'échange pas une réponse 4xx/5xx : sur une erreur 500, le visiteur
    ne voyait jamais aucune suggestion, sans explication.

    La recherche parmis nos tables (communes, départements, régions) est
    neutralisée ici : elle ne dépend d'aucun service externe et n'a donc pas à
    tomber en panne, mais elle lit la base, inaccessible à un `SimpleTestCase`
    (cf. en-tête du module).
    """

    def _get(self, q):
        requete = RequestFactory().get("/circonscriptions/recherche/", {"q": q})
        with mock.patch(
            "apps.site.views.recherche._territoires_depuis_saisie",
            return_value={"communes": [], "departements": [], "regions": []},
        ):
            return RechercheTerritoireView.as_view()(requete)

    @mock.patch("apps.site.views.recherche.geocodage.rechercher_adresse")
    def test_timeout_rend_un_message_en_200(self, rechercher):
        rechercher.side_effect = requests.Timeout("lecture expirée")

        with self.assertLogs("apps.site.views", level="WARNING"):
            reponse = self._get("20 avenue de Ségur Paris")

        self.assertEqual(reponse.status_code, 200)
        self.assertContains(reponse, "ne répond pas")
        self.assertNotContains(reponse, "Aucun résultat")

    @mock.patch("apps.site.views.recherche.geocodage.rechercher_adresse")
    def test_erreur_http_rend_un_message_en_200(self, rechercher):
        rechercher.side_effect = requests.HTTPError("503 Service Unavailable")

        with self.assertLogs("apps.site.views", level="WARNING"):
            reponse = self._get("Lyon")

        self.assertContains(reponse, "ne répond pas")

    @mock.patch("apps.site.views.recherche.geocodage.rechercher_adresse", return_value=[])
    def test_aucun_resultat_reste_distinct_de_la_panne(self, rechercher):
        reponse = self._get("zzzz")

        self.assertContains(reponse, "Aucun résultat")
        self.assertNotContains(reponse, "ne répond pas")


_AUCUN_ELU = {
    "deputes": [],
    "deputes_anciens": [],
    "senateurs": [],
    "senateurs_anciens": [],
    "nombre_anciens": 0,
}


class RechercheParPaysTests(SimpleTestCase):
    """Français établis hors de France : pays de résidence -> circonscription."""

    def _get(self, pays, trouve):
        requete = RequestFactory().get("/circonscriptions/pays/", {"pays": pays})
        with mock.patch("apps.site.views.recherche.PaysFrancaisEtranger.objects") as objets:
            objets.select_related.return_value.filter.return_value.first.return_value = trouve
            reponse = RechercheParPaysView.as_view()(requete)
        objets.select_related.return_value.filter.assert_called_once_with(nom=pays)
        return reponse

    @mock.patch("apps.site.views.recherche._elus_nationaux", return_value=_AUCUN_ELU)
    def test_pays_connu_resout_sa_circonscription(self, elus_nationaux):
        circonscription = Circonscription(
            code="ZZ07", departement_nom="Français établis hors de France", numero=7
        )
        pays = PaysFrancaisEtranger(nom="Allemagne", circonscription=circonscription)

        reponse = self._get("Allemagne", pays)

        elus_nationaux.assert_called_once_with(
            "Français établis hors de France", 7, "Français établis hors de France"
        )
        self.assertContains(
            reponse, "Allemagne : Français établis hors de France (7e circonscription)"
        )
        # Pas d'élus locaux à l'étranger.
        self.assertNotContains(reponse, "Élus locaux")

    @mock.patch("apps.site.views.recherche._elus_nationaux")
    def test_pays_inconnu_rend_un_message(self, elus_nationaux):
        reponse = self._get("Atlantide", None)

        elus_nationaux.assert_not_called()
        self.assertEqual(reponse.status_code, 200)
        self.assertContains(reponse, "Pays inconnu")


class PeriodeScrutinsSenatTests(SimpleTestCase):
    """Filtre "Période" de /scrutins/ : toutes les sessions Sénat importées.

    Il ne proposait que les sessions rejouées par Beat (2020 et suivantes),
    alors que les sessions closes 2006-2019 sont aussi en base.
    """

    def test_sessions_anterieures_et_courantes_dans_l_ordre(self):
        sessions = _sessions_senat_couvertes()

        self.assertEqual(sessions[0], "2006")
        self.assertIn("2019", sessions)
        self.assertIn("2020", sessions)
        self.assertEqual(sessions, sorted(sessions))

    @mock.patch("django.views.generic.list.MultipleObjectMixin.get_queryset")
    def test_session_anterieure_filtre_les_scrutins(self, get_queryset):
        vue = ScrutinListView()
        vue.request = RequestFactory().get("/scrutins/", {"periode": "SENAT-2007"})

        vue.get_queryset()

        get_queryset.return_value.select_related.return_value.filter.assert_called_once_with(
            chambre="SENAT", periode="2007"
        )



# Ces tests rendent des pages entières, donc des `{% static %}`. Avec le
# stockage à manifeste de la production (DEBUG=False), ils exigeaient un
# `collectstatic` préalable et échouaient sur un checkout neuf
# (« Missing staticfiles manifest entry »). Le stockage simple suffit : ce
# qu'ils vérifient est le HTML, pas le hachage des noms de fichiers.
_STOCKAGE_STATIQUE_SIMPLE = override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)


@_STOCKAGE_STATIQUE_SIMPLE
class CarteHtmlContratTests(SimpleTestCase):
    """Contrat accessible et utilitaire du HTML servi pour la carte.

    Ces tests vérifient ce qu'un visiteur perçoit réellement — le HTML rendu,
    pas le texte des sources — parce que la carte est pilotée par du JavaScript
    dont le comportement ne peut pas être testers ici (pas de runner JS dans le
    projet) : le reste de son comportement (clavier, molette, focus,Survol) est
    vérifié manuellement dans un navigateur réel au développement.

    Chaque test porte sur un défaut réellement constaté : conteneur sans nom
    accessible, résultat jamais annoncé, panneau ni dialogue ni focusable,
    page morte sans JavaScript.
    """

    def setUp(self):
        # La page rend aussi le sélecteur « Vous vivez à l'étranger ? », qui
        # lit `PaysFrancaisEtranger` à chaque rendu. Ce module est sans base
        # (SimpleTestCase, cf. en-tête) : on neutralise cette lecture, qui n'est
        # pas l'objet de ces tests.
        patcher = mock.patch("apps.site.views.recherche.PaysFrancaisEtranger")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _rendu_page(self):
        reponse = RechercheCirconscriptionView.as_view()(
            RequestFactory().get("/circonscriptions/")
        )
        return reponse.render().content.decode()

    def test_carte_nommee_decrite_et_focusable(self):
        html = self._rendu_page()

        conteneur = re.search(r"<div id=\"carte\"[^>]*>", html)
        self.assertIsNotNone(conteneur, "le conteneur de carte a disparu")
        attributs = dict(re.findall(r"([a-zA-Z-]+)=\"([^\"]*)\"", conteneur.group(0)))
        # Sans rôle ni nom, un lecteur d'écran annonçait « groupe » sans dire
        # de quoi il s'agit. Le mode d'emploi décrit par `aria-describedby` a
        # été supprimé (demande explicite) : s'il revenait un jour, l'attribut
        # doit pointer un id EXISTENT, sinon la description n'est pas lue.
        self.assertEqual(attributs["role"], "region")
        self.assertTrue(attributs["aria-label"])
        if "aria-describedby" in attributs:
            self.assertIn(f'id="{attributs["aria-describedby"]}"', html)

    def test_les_changements_de_carte_sont_annonces(self):
        html = self._rendu_page()

        # Échelon affiché, contours en cours de chargement, erreur réseau,
        # résultat obtenu : rien de tout cela n'était annoncé avant.
        self.assertRegex(html, r'id="carte-statut"[^>]*role="status"')

    def test_puces_dechelon_avec_le_defaut_regions(self):
        html = self._rendu_page()

        # Les puces sont le SEUL contrôle de l'échelon (le <select> de la barre
        # d'outils a été supprimé) : elles doivent donc porter les cinq
        # échelons, le défaut coché, et le libellé complet de chacun — c'est lui
        # qui est annoncé au lecteur d'écran quand l'échelon change, le texte
        # affiché étant abrégé.
        puces = re.search(r'<div class="carte-puces".*?</div>', html, re.DOTALL).group(0)
        valeurs = re.findall(r'data-niveau="([^"]+)"', puces)
        self.assertEqual(valeurs, [n for n, _, _ in NIVEAUX_CARTE])
        self.assertIn(f'data-niveau-defaut="{NIVEAU_CARTE_DEFAUT}"', html)
        coches = re.findall(r'data-niveau="([^"]+)"\s+data-libelle="([^"]*)"\s+aria-checked="([^"]*)"', puces)
        self.assertEqual(
            [valeur for valeur, _, etat in coches if etat == "true"],
            [NIVEAU_CARTE_DEFAUT],
        )
        for valeur, libelle in re.findall(r'data-niveau="([^"]+)"\s+data-libelle="([^"]*)"', puces):
            if valeur == NIVEAU_CARTE_DEFAUT:
                self.assertEqual(libelle, NIVEAUX_CARTE_LIBELLES[NIVEAU_CARTE_DEFAUT])

    def test_fiche_de_resultat_nommee_focusable_et_fermable(self):
        html = self._rendu_page()

        # La fiche a quitté la popup posée sur la carte pour un bloc du flux de
        # la page : `region` (et non `dialog` — ce n'est pas une fenêtre
        # modale), focusable pour recevoir le focus à l'ouverture, et masquée
        # tant qu'aucun résultat ne l'a remplie.
        fiche = re.search(r'<section id="fiche-territoire"[^>]*>', html)
        self.assertIsNotNone(fiche, "la fiche de résultat a disparu")
        attributs = dict(re.findall(r"([a-zA-Z-]+)=\"([^\"]*)\"", fiche.group(0)))
        self.assertEqual(attributs["role"], "region")
        self.assertEqual(attributs["tabindex"], "-1")
        self.assertTrue(attributs["aria-label"])
        # `hidden` est un attribut booléen : sans « ="..." » à capturer, et
        # collé au chevron fermant dans le HTML rendu par Django.
        self.assertIn("hidden", re.split(r"[>\s]", fiche.group(0)))
        # Cible des échanges htmx et bouton de fermeture : sans eux, un clic sur
        # la carte n'a nulle part où afficher son résultat.
        self.assertIn('id="resultat-circonscription"', html)
        self.assertIn('id="fermer-fiche"', html)

    def test_repli_sans_javascript(self):
        html = self._rendu_page()

        # Sans JavaScript, la carte est une zone vide ET la recherche d'adresse
        # était inerte (htmx) : la page entière était morte. Le formulaire est
        # donc un GET classique vers la page de recherche, et le repli est
        # annoncé.
        formulaire = re.search(r"<form[^>]*>", html)
        self.assertIn('method="get"', formulaire.group(0))
        self.assertIn('/circonscriptions/', formulaire.group(0))
        self.assertIn("<noscript>", html)

    def test_maplibre_charge_en_module_es(self):
        html = self._rendu_page()

        # MapLibre 6 n'est publié qu'en module ES : l'ancien bundle UMD
        # (`maplibre-gl.js` en `<script src>`) n'existe plus, et un module
        # chargé par un script classique est une erreur de syntaxe — la carte
        # tomberait sur son repli « indisponible » sans autre signe.
        self.assertNotIn("site/js/maplibre-gl.js", html)
        module = re.search(r'<script type="module">(.*?)</script>', html, re.S)
        self.assertIsNotNone(module, "le chargement en module ES a disparu")
        self.assertIn('from "/static/site/js/maplibre-gl.mjs"', module.group(1))
        # Le worker a sa propre URL `{% static %}` : en production, les noms
        # sont hachés et la détection automatique viserait le nom non haché.
        self.assertIn('setWorkerUrl("/static/site/js/maplibre-gl-worker.mjs")', module.group(1))
        # Le script de la carte, classique, lit toujours ce nom global.
        self.assertIn("window.maplibregl = maplibregl", module.group(1))

    def test_recherche_annonce_ses_suggestions(self):
        html = self._rendu_page()

        # Le champ commande une liste de suggestions : sans `combobox` et sans
        # `aria-expanded`, un lecteur d'écran annonçait un champ de texte
        # ordinaire et n'annonçait rien à l'apparition des résultats. Les
        # `aria-*` restants pointent vers des id EXISTANTS, sans quoi ils ne
        # sont rien.
        champ = re.search(r"<input[^>]*id=\"adresse-recherche\"[^>]*>", html).group(0)
        attributs = dict(re.findall(r"([a-zA-Z-]+)=\"([^\"]*)\"", champ))
        self.assertEqual(attributs["role"], "combobox")
        self.assertEqual(attributs["aria-expanded"], "false")
        self.assertEqual(attributs["aria-autocomplete"], "list")
        self.assertIn(f'id="{attributs["aria-controls"]}"', html)
        self.assertIn('id="suggestions"', html)

    def test_legende_de_la_carte_repliable(self):
        html = self._rendu_page()

        # Sur téléphone, la légende ouverte recouvrait la moitié de la carte :
        # son titre la replie, donc `aria-expanded` décrit un état réel et
        # `aria-controls` pointe vers la liste qu'il cache.
        bascule = re.search(r"<button[^>]*data-carte-legende-bascule[^>]*>", html).group(0)
        attributs = dict(re.findall(r"([a-zA-Z-]+)=\"([^\"]*)\"", bascule))
        self.assertEqual(attributs["aria-expanded"], "true")
        self.assertIn(f'id="{attributs["aria-controls"]}"', html)
        self.assertIn("data-carte-legende-liste", html)

    def test_carte_hors_gouttiere_sur_la_page_dediee(self):
        html = self._rendu_page()

        # La carte de cette page sort de la gouttière du conteneur
        # (`.carte-pleine-largeur`, cf. custom.css) : sans cet enveloppe, la
        # feuille de style n'a plus rien à accrocher et la page retombe sur la
        # largeur du contenu.
        self.assertIn('class="carte-pleine-largeur"', html)


    def test_suggestions_sont_de_vrais_liens_sans_javascript(self):
        suggestion = {
            "geometry": {"type": "Point", "coordinates": [7.75, 48.58]},
            "properties": {"citycode": ["67482"], "label": "Strasbourg", "type": "municipality"},
        }
        html = render_to_string(
            "site/_adresse_suggestions_fragment.html", {"suggestions": [suggestion]}
        )

        # `href="#"`: sans JavaScript, le clic ne menait nulle part. Le lien
        # doit porter les coordonnées vers la page de recherche, `data-hx-get`
        # restant présent pour le chemin htmx.
        href = re.search(r'<a href="([^"]+)"', html).group(1)
        self.assertIn("lat=48.58", href)
        self.assertIn("lon=7.75", href)
        self.assertIn('data-hx-get="/circonscriptions/point/', html)


class FichePointLieuTests(SimpleTestCase):
    """La fiche d'un **point** nomme le lieu résolu.

    C'est la réponse même de « où suis-je ? » : sans elle, la fiche affichait
    « Hérault (8e circonscription) » et laissait le visiteur sans repère après
    un clic n'importe où, ou après sa géolocalisation. Le département est
    nommé, pas codé (« (34) » ne désigne rien pour le visiteur).
    """

    def _rendu(self, **contexte):
        return render_to_string("site/_circonscription_resultat_fragment.html", contexte)

    def test_le_lieu_resolu_est_nomme(self):
        commune = mock.Mock(nom="Montpellier", departement_code="34")
        html = self._rendu(
            circonscription=mock.Mock(__str__=lambda self: "Hérault (8e circonscription)"),
            commune=commune,
            commune_departement="Hérault",
        )

        self.assertIn("Vos élus à Montpellier (Hérault)", html)
        # `data-lieu` est relu par le JS pour l'annonce vocale : sans lui, le
        # lecteur d'écran se contentait de « fiche affichée ».
        self.assertIn('data-lieu="Montpellier"', html)

    def test_hors_commune_connue_la_fiche_reste_valide(self):
        # Géocodage inverse en échec, ou commune absente du référentiel : la
        # fiche doit encore afficher les élus nationaux, sans ligne de lieu.
        html = self._rendu(
            circonscription=mock.Mock(__str__=lambda self: "Hérault (8e circonscription)"),
            deputes=[],
            senateurs=[],
        )

        self.assertIn("Hérault (8e circonscription)", html)
        self.assertNotIn("fiche-lieu", html)


class ContoursTerritoiresTests(SimpleTestCase):
    """
    Ce que l'endpoint de contours renvoie au front : une `FeatureCollection`
    GeoJSON de la fenêtre visible, consommée par MapLibre.

    La requête est du SQL brut (voir `ContoursTerritoiresView`), on simule donc
    le curseur plutôt que l'ORM, et on vérifie ce qui compte vraiment : la bonne
    table par échelon, la simplification faite en base, et les couleurs **lues**
    et non recalculées.
    """

    LIGNE = ("67", "Bas-Rhin", "RN", "#000091", '{"type": "Polygon", "coordinates": []}')

    def _get(self, **parametres):
        return ContoursTerritoiresView.as_view()(
            RequestFactory().get("/circonscriptions/contours/", parametres)
        )

    def _get_avec_curseur(self, lignes=None, **parametres):
        """Appel de la vue avec un curseur simulé : aucun accès base."""
        # On remplace la connexion entière plutôt que `cursor` : Django
        # installe lui-même un bloqueur sur le curseur en `SimpleTestCase`, et
        # un mock posé par-dessus se fait écraser.
        connexion = mock.MagicMock()
        curseur = connexion.cursor.return_value.__enter__.return_value
        # `fetchall()` renvoie des **lignes**, chacune une ligne SQL : une seule
        # ligne ici, `[LIGNE]` — passer les colonnes à plat ferait exploser le
        # dépaquetage de la vue.
        curseur.fetchall.return_value = [self.LIGNE] if lignes is None else list(lignes)
        with mock.patch("apps.site.views.carte.connection", connexion):
            reponse = self._get(**parametres)
        return reponse, curseur.execute

    def test_bbox_absente_ou_illisible_ne_requete_pas_la_base(self):
        # « nan »/« inf » passent `float()` mais font lever GEOS : ils doivent
        # être écartés comme une bbox illisible, pas finir en erreur 500.
        for bbox in ["", "abc", "1,2,3", "a,b,c,d", "nan,nan,nan,nan", "-inf,0,inf,1"]:
            with self.subTest(bbox=bbox), mock.patch("apps.site.views.carte.connection") as connexion:
                reponse = self._get(bbox=bbox)

                connexion.cursor.assert_not_called()
                self.assertEqual(
                    json.loads(reponse.content), {"type": "FeatureCollection", "features": []}
                )

    def test_chaque_echelon_uses_sa_table(self):
        for niveau, _, _ in NIVEAUX_CARTE:
            with self.subTest(niveau=niveau):
                _, execute = self._get_avec_curseur(niveau=niveau, bbox="7,48,8,49")

                self.assertIn(_TABLES_PAR_NIVEAU[niveau][0], execute.call_args[0][0])

    def test_echelon_inconnu_replie_sur_le_defaut(self):
        _, execute = self._get_avec_curseur(niveau="pirates", bbox="7,48,8,49")

        self.assertIn(_TABLES_PAR_NIVEAU[NIVEAU_CARTE_DEFAUT][0], execute.call_args[0][0])

    def test_vue_trop_large_pour_un_echelon_fin(self):
        # Les communes pèsent 5,3 Mo sur une vue de 8° de large : l'endpoint
        # refuse plutôt que de renvoyer 35 000 polygones illisibles, et dit
        # pourquoi (texte repris tel quel dans l'annonce du lecteur d'écran).
        with mock.patch("apps.site.views.carte.connection") as connexion:
            reponse = self._get(niveau="communes", bbox="-5,41,10,52")

        connexion.cursor.assert_not_called()
        payload = json.loads(reponse.content)
        self.assertEqual(payload["features"], [])
        self.assertEqual(payload["message"], "Zoomez pour afficher les communes.")

    def test_simplification_adaptee_a_l_etendue_de_la_vue(self):
        # Vue étroite : plancher de l'échelon. Vue large : c'est l'étendue qui
        # fixe la précision, sinon 20 Mo pour la France entière (mesuré).
        self.assertEqual(_tolerance("circonscriptions", (7.0, 48.0, 7.1, 48.1)), 0.0005)
        self.assertEqual(
            _tolerance("circonscriptions", (-5.0, 41.0, 10.0, 52.0)), 15.0 / 300
        )

    def test_simplification_en_base_et_avant_reprojection(self):
        # L'ordre compte : la tolérance est en degrés, l'appliquer après un
        # passage en 3857 revient à simplifier de 5 cm (mesuré : 20 Mo au lieu
        # de 247 Ko sur les 539 circonscriptions).
        _, execute = self._get_avec_curseur(niveau="circonscriptions", bbox="-5,41,10,52")

        self.assertIn("ST_Simplify(geometrie, %s, true)", execute.call_args[0][0])
        self.assertNotIn("ST_Transform", execute.call_args[0][0])

    def test_proprietes_completes_avec_la_couleur_lue_en_base(self):
        reponse, _ = self._get_avec_curseur(niveau="departements", bbox="7,48,8,49")

        proprietes = json.loads(reponse.content)["features"][0]["properties"]
        self.assertEqual(proprietes["code"], "67")
        self.assertEqual(proprietes["libelle"], "Bas-Rhin")
        # La couleur vient des colonnes dénormalisées (précalculées par
        # `recalculer_cartes_politiques`) : c'est ce qui a fait passer
        # l'endpoint de 1,69 s à 0,09 s sur la France entière.
        self.assertEqual(proprietes["parti_code"], "RN")
        self.assertEqual(proprietes["parti_couleur"], "#000091")


class LegendeTerritoiresTests(SimpleTestCase):
    """
    La légende est une requête d'agrégation distincte : la sommer côté client
    donnerait une légende qui change à chaque déplacement, et coûterait un
    aller-retour par territoire.
    """

    def _get(self, **parametres):
        return TerritoiresLegendeView.as_view()(
            RequestFactory().get("/circonscriptions/legende/", parametres)
        )

    def test_bbox_invalide_repond_vide(self):
        for bbox in ["pourquoi", "nan,nan,nan,nan", "-inf,0,inf,1"]:
            with self.subTest(bbox=bbox), mock.patch("apps.site.views.carte.MODELES_PAR_NIVEAU_CARTE", {}):
                reponse = self._get(niveau="regions", bbox=bbox)

                self.assertEqual(json.loads(reponse.content)["partis"], [])

    def _modele(self, territoires, details=None):
        """Mock d'un échelon : `territoires` est le compte par parti en tête,
        `details` les `sieges_par_parti` des territoires visibles."""
        modele = mock.Mock()
        filtre = modele.objects.filter.return_value
        (
            filtre.exclude.return_value.values.return_value.annotate.return_value
            .values_list.return_value
        ) = territoires
        filtre.values_list.return_value = details or []
        return modele

    def _partis(self, niveau, modele, circonscriptions=None):
        with (
            mock.patch("apps.site.views.carte.MODELES_PAR_NIVEAU_CARTE", {niveau: modele}),
            mock.patch("apps.site.views.carte.Circonscription") as circo,
            mock.patch("apps.site.views.carte.Parti") as parti,
        ):
            (
                circo.objects.filter.return_value.exclude.return_value.values.return_value
                .annotate.return_value.values_list.return_value
            ) = circonscriptions or []
            parti.objects.filter.return_value.values_list.return_value = [
                ("RN", "#000091"),
                ("SOC", "#FF8080"),
                ("LFI", "#C00D0D"),
            ]
            reponse = self._get(niveau=niveau, bbox="2,45,3,47")
        return circo, json.loads(reponse.content)["partis"]

    def test_sieges_de_tous_les_partis_par_chambre(self):
        # Avant : seuls comptaient les sièges du parti en tête de chaque
        # territoire — LFI, deuxième partout, n'avait aucun siège — et
        # députés et sénateurs étaient additionnés.
        regions = self._modele(
            [("RN", 1), ("SOC", 1)],
            [
                {"RN": {"AN": 10}, "SOC": {"AN": 2, "SENAT": 2}, "LFI": {"AN": 3}},
                {"SOC": {"SENAT": 6}, "RN": {"AN": 4}},
            ],
        )

        circo, partis = self._partis("regions", regions)

        self.assertEqual(
            [(p["sigle"], p["deputes"], p["senateurs"], p["territoires"]) for p in partis],
            [("RN", 14, 0, 1), ("SOC", 2, 8, 1), ("LFI", 3, 0, 0)],
        )
        self.assertEqual(partis[0]["couleur"], "#000091")
        circo.objects.filter.assert_not_called()

    def test_communes_comptent_les_deputes_une_seule_fois(self):
        # Avant : chaque commune comptait le député de sa circonscription,
        # soit des milliers de « sièges » pour un parti à l'échelle nationale.
        communes = self._modele([("RN", 900), ("SOC", 300)])

        _, partis = self._partis("communes", communes, [("RN", 7), ("SOC", 4), ("LFI", 2)])

        self.assertEqual(
            [(p["sigle"], p["deputes"], p["senateurs"], p["territoires"]) for p in partis],
            [("RN", 7, 0, 900), ("SOC", 4, 0, 300), ("LFI", 2, 0, 0)],
        )
        communes.objects.filter.return_value.values_list.assert_not_called()


class DetailSiegesTests(SimpleTestCase):
    """
    `sieges_par_parti` n'est écrit que sur les échelons dont les sièges
    s'additionnent sans doublon (régions, départements), chambre par
    chambre : c'est ce que somme la légende de la carte.
    """

    POSITIONS = {"LFI": -80, "RN": 80, "SOC": -40}

    def _colorer(self, modele, chambres=None):
        territoire = modele(code="X")
        with mock.patch.object(modele.objects, "all") as tous, mock.patch.object(
            modele.objects, "bulk_update"
        ) as ecriture:
            tous.return_value.only.return_value.iterator.return_value = [territoire]
            _colorer(modele, {"X": {"RN": 3, "SOC": 5}}, self.POSITIONS, {}, chambres)
        return territoire, ecriture.call_args.args[1]

    def test_region_garde_le_detail_par_parti_et_par_chambre(self):
        chambres = {"X": {"AN": {"RN": 3, "SOC": 1, "LFI": 0}, "SENAT": {"SOC": 4}}}

        region, champs = self._colorer(Region, chambres)

        self.assertEqual(region.sieges_par_parti, {"RN": {"AN": 3}, "SOC": {"AN": 1, "SENAT": 4}})
        self.assertEqual((region.parti_code, region.parti_sieges, region.sieges_total), ("SOC", 5, 8))
        self.assertIn("sieges_par_parti", champs)

    def test_commune_sans_detail(self):
        _, champs = self._colorer(Commune)

        self.assertNotIn("sieges_par_parti", champs)


class RattachementCommuneCirconscriptionTests(SimpleTestCase):
    """
    Le rattachement commune -> circonscriptions détermine les députés d'une
    fiche commune et la couleur aux échelons commune, EPCI et département. Il
    vient de la liste officielle des bureaux de vote : un recoupement des
    contours communaux, simplifiés à ~1 km, débordait sur les circonscriptions
    voisines, et le seul centroïde n'en donnait qu'une à Lyon, qui en a quatre.
    """

    def test_une_commune_a_les_circonscriptions_de_ses_bureaux(self):
        bureaux = [
            {"codeDepartement": "69", "codeCommune": "69123", "codeCirconscription": "6902"},
            {"codeDepartement": "69", "codeCommune": "69123", "codeCirconscription": "6901"},
            {"codeDepartement": "69", "codeCommune": "69123", "codeCirconscription": "6901"},
            {"codeDepartement": "01", "codeCommune": "01001", "codeCirconscription": "0104"},
            {"codeDepartement": "ZN", "codeCommune": "98818", "codeCirconscription": "ZN01"},
        ]

        self.assertEqual(
            circonscriptions_par_commune(bureaux),
            {"69123": ["6901", "6902"], "01001": ["0104"], "98818": ["ZN01"]},
        )

    def test_les_arrondissements_ont_les_circonscriptions_de_leurs_bureaux(self):
        # Paris 12e : 7507 et 7508. Son centroïde (bois de Vincennes) le
        # rattachait à la 9406, une circonscription du Val-de-Marne.
        bureaux = [
            {"codeCommune": "75056", "numeroBureauVote": "1201", "codeCirconscription": "7507"},
            {"codeCommune": "75056", "numeroBureauVote": "1240", "codeCirconscription": "7508"},
            {"codeCommune": "75056", "numeroBureauVote": "0101", "codeCirconscription": "7501"},
            {"codeCommune": "13055", "numeroBureauVote": "1610", "codeCirconscription": "1307"},
            {"codeCommune": "69123", "numeroBureauVote": "0901", "codeCirconscription": "6902"},
            # Lyon publie aussi un bureau « 0001 » : aucun arrondissement 0.
            {"codeCommune": "69123", "numeroBureauVote": "0001", "codeCirconscription": "6904"},
            # Hors Paris/Lyon/Marseille, le numéro n'est pas un arrondissement.
            {"codeCommune": "01001", "numeroBureauVote": "0201", "codeCirconscription": "0104"},
        ]

        self.assertEqual(
            circonscriptions_par_commune(bureaux),
            {
                "75056": ["7501", "7507", "7508"],
                "75112": ["7507", "7508"],
                "75101": ["7501"],
                "13055": ["1307"],
                "13216": ["1307"],
                "69123": ["6902", "6904"],
                "69389": ["6902"],
                "01001": ["0104"],
            },
        )

    def test_les_bureaux_des_francais_de_l_etranger_sont_ignores(self):
        bureaux = [{"codeDepartement": "ZZ", "codeCommune": "", "codeCirconscription": "ZZ01"}]

        self.assertEqual(circonscriptions_par_commune(bureaux), {})

    def test_repli_par_le_centroide_et_pas_par_containment(self):
        # Repli des communes absentes de la liste : le containment exact ne
        # trouve aucune commune (contours communaux simplifiés à ~1 km, contre
        # des circonscriptions au mètre) ; le centroïde en donne exactement une.
        with mock.patch("apps.territoires.tasks.connection") as connexion:
            curseur = connexion.cursor.return_value.__enter__.return_value
            curseur.fetchall.side_effect = [[("67482", "6701"), ("67481", "6702")]]

            rattachement = _rattachement_par_centroide(["67482", "67481"])

        sql = curseur.execute.call_args_list[0][0][0]
        self.assertIn("ST_Centroid", sql)
        self.assertNotIn("contained_by", sql)
        self.assertEqual(rattachement, {"67482": ["6701"], "67481": ["6702"]})

    def test_repli_sans_commune_a_rattacher(self):
        self.assertEqual(_rattachement_par_centroide([]), {})


class PartiMajoritaireTests(SimpleTestCase):
    """
    Le parti majoritaire d'un territoire, et le départage des égalités : sans
    règle explicite, un territoire à autant de sièges changerait de couleur d'un
    recalcul à l'autre.
    """

    POSITIONS = {"LFI": -80, "RN": 80}

    def test_le_plus_de_sieges_gagne(self):
        dominant, sieges = _dominant({"LFI": 3, "RN": 4}, self.POSITIONS)

        self.assertEqual((dominant, sieges), ("RN", 4))

    def test_egalite_departagee_par_la_position_politique(self):
        # Deux partis à autant de sièges : le plus à gauche l'emporte, comme
        # dans l'ordre de l'hémicycle du site.
        dominant, sieges = _dominant({"LFI": 1, "RN": 1}, self.POSITIONS)

        self.assertEqual((dominant, sieges), ("LFI", 1))

    def test_aucun_parti_connu(self):
        self.assertEqual(_dominant({}, self.POSITIONS), (None, 0))

    def test_les_senateurs_sans_groupe_ne_sont_pas_un_parti(self):
        # Juste après un renouvellement, tous les sénateurs sont « AUCUN » le
        # temps que les groupes se forment : la carte virait au gris.
        positions = dict(self.POSITIONS, AUCUN=0)

        self.assertEqual(_dominant({"AUCUN": 5, "RN": 1}, positions), ("RN", 1))
        self.assertEqual(_dominant({"AUCUN": 5}, positions), (None, 0))

    def test_les_elus_sans_parti_ne_sont_pas_comptes(self):
        # Un élu sans parti n'a pas de couleur : le compter en « sans parti »
        # fausserait la comparaison entre partis.
        sans_parti = mock.Mock()
        sans_parti.dernier_parti = None

        self.assertEqual(_sieges_par_parti([sans_parti])[0], {})



@_STOCKAGE_STATIQUE_SIMPLE
class FicheTerritoireSansJavaScriptTests(SimpleTestCase):
    """Le lien d'une suggestion de territoire suivi **sans JavaScript**.

    C'est le seul chemin qui affiche une fiche de territoire sans htmx : la
    page rend elle-même le résultat à partir de `?niveau=&code=`. Il répondait
    500 — un appel à un nom de fonction inexistant — ce qui rendait la
    recherche inutilisable pour qui a JavaScript désactivé (ou chez qui le
    script ne se charge pas), précisément le public que ce chemin existe pour.
    """

    def setUp(self):
        # Sélecteur de pays (main, 2026-10-04) : la vue lit
        # `PaysFrancaisEtranger` à chaque rendu, et ce module est sans base.
        patcher = mock.patch("apps.site.views.recherche.PaysFrancaisEtranger")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_territoire_dans_l_url_rend_sa_fiche(self):
        departement = mock.Mock()
        departement.objects.get.return_value = mock.Mock(nom="Hérault", code="34")

        with mock.patch(
            "apps.site.views.recherche.MODELES_PAR_NIVEAU_CARTE", {"departements": departement}
        ), mock.patch("apps.site.views.recherche._elus_territoire", return_value={}):
            reponse = RechercheCirconscriptionView.as_view()(
                RequestFactory().get(
                    "/circonscriptions/", {"niveau": "departements", "code": "34"}
                )
            )

        html = reponse.render().content.decode()
        self.assertEqual(reponse.status_code, 200)
        # Le titre de la fiche, pas seulement la présence du nom dans la page :
        # un contexte mal construit ne donnait aucun `<h2>` du tout.
        self.assertIn("<h2>Hérault</h2>", html)


class TerritoireElusTests(SimpleTestCase):
    """Fiche d'un territoire : ce que le clic sur la carte doit produire."""

    def _get(self, **parametres):
        return TerritoireElusView.as_view()(RequestFactory().get("/circonscriptions/territoire/", parametres))

    def test_echelon_inconnu(self):
        reponse = self._get(niveau="pirates", code="84")
        self.assertContains(reponse, "Territoire inconnu")

    def test_code_absent(self):
        reponse = self._get(niveau="regions", code="")
        self.assertContains(reponse, "Territoire inconnu")

    def test_territoire_introuvable(self):
        # Le code peut être périmé dans l'URL (ou inventé) : la vue doit
        # répondre un message, pas une erreur 500.
        modele = mock.Mock()
        modele.DoesNotExist = MODELES_PAR_NIVEAU_CARTE["regions"].DoesNotExist
        modele.objects.get.side_effect = MODELES_PAR_NIVEAU_CARTE["regions"].DoesNotExist
        with mock.patch.dict(MODELES_PAR_NIVEAU_CARTE, {"regions": modele}):
            reponse = self._get(niveau="regions", code="999")
        self.assertContains(reponse, "Territoire introuvable")

    def test_fiche_rendue_avec_le_territoire(self):
        territoire = mock.Mock()
        territoire.code = "44"
        territoire.nom = "Grand Est"
        modele = mock.Mock()
        modele.objects.get.return_value = territoire
        with mock.patch.dict(MODELES_PAR_NIVEAU_CARTE, {"regions": modele}), mock.patch(
            "apps.site.views.carte._elus_territoire",
            return_value={"deputes": [], "senateurs": [], "conseillers": []},
        ):
            reponse = self._get(niveau="regions", code="44", lat="48.5", lon="7.7")

        self.assertContains(reponse, "Grand Est")
        self.assertContains(reponse, "Régions")
        # Le bouton « Qui me représente ici ? » emporte les coordonnées du
        # clic, formatées à la 5e décimale : sans elles, le clic sur la carte
        # perdrait la question d'origine du site.
        self.assertContains(reponse, "lat=48.50000")
        self.assertContains(reponse, "lon=7.70000")

    def test_coordonnees_illisibles_ne_cassent_pas_la_fiche(self):
        territoire = mock.Mock()
        territoire.code = "44"
        territoire.nom = "Grand Est"
        modele = mock.Mock()
        modele.objects.get.return_value = territoire
        with mock.patch.dict(MODELES_PAR_NIVEAU_CARTE, {"regions": modele}), mock.patch(
            "apps.site.views.carte._elus_territoire",
            return_value={"deputes": [], "senateurs": [], "conseillers": []},
        ):
            reponse = self._get(niveau="regions", code="44", lat="ici", lon="là-bas")

        self.assertContains(reponse, "Grand Est")
