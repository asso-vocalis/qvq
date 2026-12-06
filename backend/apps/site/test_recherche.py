"""
Recherche sans accent indexée (config/recherche.py), contre une vraie base :
la fonction qvq_unaccent() et les index trigramme n'existent que dans
PostgreSQL. Lancés par scripts/verifier.sh ou la CI, sous le rôle applicatif
de production (voir test_base_reelle.py).
"""
from datetime import date

from django.db import connection
from django.test import RequestFactory, TestCase
from django.utils import timezone

from apps.elus.models import Elu
from apps.elus_territoriaux.models import ECHELON_COMMUNE, EluTerritorial
from apps.scrutins.models import Scrutin
from apps.site.views.elus import EluListView
from apps.site.views.scrutins import ScrutinListView


def _liste(vue, url, **parametres):
    instance = vue()
    instance.setup(RequestFactory().get(url, parametres))
    instance.kwargs = {}
    return instance.get_queryset()


def _plan(queryset):
    """Plan d'exécution, lecture séquentielle désactivée : sur une table de
    quelques lignes, PostgreSQL la préférerait à tout index, et le test ne
    dirait rien de l'essentiel — l'expression de la requête est-elle bien
    celle de l'index ?"""
    sql, parametres = queryset.query.sql_with_params()
    with connection.cursor() as curseur:
        curseur.execute("SET LOCAL enable_seqscan = off")
        curseur.execute("EXPLAIN " + sql, parametres)
        return "\n".join(ligne[0] for ligne in curseur.fetchall())


def _elu_territorial(nom, prenom, commune):
    return EluTerritorial.objects.create(
        echelon=ECHELON_COMMUNE, nom=nom, prenom=prenom, commune_nom=commune,
        identifiant_source=f"RNE-{nom}-{prenom}", derniere_vue_le=timezone.now(),
    )


class RechercheSansAccentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.elu = Elu.objects.create(nom="Mélenchon", prenom="Jean-Luc", chambre="AN", identifiant_source="PA1",
                                     mandat_en_cours=True)
        cls.maire = _elu_territorial("Pérès", "Hélène", "Saint-Étienne")
        cls.autre = _elu_territorial("Dupont", "Jean", "Montpellier")
        cls.scrutin = Scrutin.objects.create(titre="Réforme des retraites", chambre="AN",
                                             date_scrutin=date(2026, 1, 10), identifiant_source="S1")

    def test_sans_accent_et_sans_casse_dans_les_deux_sens(self):
        self.assertEqual(list(_liste(EluListView, "/elus/", q="melenchon")), [self.elu])
        self.assertEqual(list(_liste(EluListView, "/elus/", echelon=ECHELON_COMMUNE, q="HELENE peres")),
                         [self.maire])
        self.assertEqual(list(_liste(EluListView, "/elus/", echelon=ECHELON_COMMUNE, lieu="saint-etienne")),
                         [self.maire])
        self.assertEqual(list(_liste(ScrutinListView, "/scrutins/", q="réforme RETRAITES")), [self.scrutin])

    def test_les_jokers_like_restent_litteraux(self):
        # « % » et « _ » tapés par un visiteur ne doivent pas tout renvoyer.
        self.assertEqual(list(_liste(EluListView, "/elus/", echelon=ECHELON_COMMUNE, q="%")), [])
        self.assertEqual(list(_liste(EluListView, "/elus/", echelon=ECHELON_COMMUNE, q="_")), [])

    def test_le_lookup_utilise_les_index_trigramme(self):
        # Le lookup seul, tel que les vues l'emploient : avec le filtre sur
        # l'échelon en plus, une table de trois lignes fait préférer l'index
        # B-tree de l'échelon, ce qui ne dirait rien de l'expression.
        cas = {
            "eluterr_nom_trgm": EluTerritorial.objects.filter(nom__sans_accent__icontains="dupont"),
            "eluterr_prenom_trgm": EluTerritorial.objects.filter(prenom__sans_accent__icontains="jean"),
            "eluterr_commune_nom_trgm": EluTerritorial.objects.filter(commune_nom__sans_accent__icontains="montp"),
            "scrutin_titre_trgm": _liste(ScrutinListView, "/scrutins/", q="retraites"),
        }
        for index, queryset in cas.items():
            with self.subTest(index=index):
                self.assertIn(index, _plan(queryset))
