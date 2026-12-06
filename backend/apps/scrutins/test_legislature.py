"""
Scrutin.periode : législature AN ou session Sénat, sur base réelle
(scripts/verifier.sh, CI) — filtre_legislature_an et la migration qui a
rempli le champ depuis identifiant_source (expression régulière PostgreSQL).
"""
import importlib
from datetime import date

from django.db import connection
from django.test import TestCase

from apps.scrutins.models import Scrutin, filtre_legislature_an
from apps.votes.models import Vote

migration_periode = importlib.import_module("apps.scrutins.migrations.0030_scrutin_periode")


def _scrutin(identifiant, chambre="AN", periode=""):
    return Scrutin.objects.create(titre=identifiant, chambre=chambre, periode=periode,
                                  date_scrutin=date(2026, 1, 10), identifiant_source=identifiant)


class FiltreLegislatureAnTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.an_17 = _scrutin("VTANR5L17V123", periode="17")
        cls.congres_17 = _scrutin("VTCGR5L17V1", periode="17")
        _scrutin("VTANR5L16V123", periode="16")
        # Même valeur, autre chambre : ne doit pas sortir.
        _scrutin("senat-17-1", chambre="SENAT", periode="17")

    def test_scrutins_de_l_assemblee_et_du_congres_de_cette_legislature(self):
        self.assertEqual(
            set(Scrutin.objects.filter(filtre_legislature_an("17"))), {self.an_17, self.congres_17}
        )

    def test_depuis_une_relation(self):
        from apps.elus.models import Elu

        elu = Elu.objects.create(nom="Dupont", prenom="Anne", chambre="AN", identifiant_source="PA1")
        vote = Vote.objects.create(elu=elu, scrutin=self.an_17, position="POUR")
        self.assertEqual(list(Vote.objects.filter(filtre_legislature_an("17", chemin="scrutin__"))), [vote])


class RemplissagePeriodeTests(TestCase):
    def test_periode_lue_dans_l_identifiant_des_scrutins_existants(self):
        attendus = {
            "VTANR5L17V123": "17",
            "VTCGR5L16V1": "16",
            # « 5L1V » : le V borne le numéro, pas de confusion avec la 17e.
            "VTANR5L1V9": "1",
            "senat-2020-1": "2020",
            "MTG-PL-2025-01-20-DEC-171427": "",
        }
        chambres = {"senat-2020-1": "SENAT", "MTG-PL-2025-01-20-DEC-171427": "UE"}
        for identifiant in attendus:
            _scrutin(identifiant, chambre=chambres.get(identifiant, "AN"))
        with connection.cursor() as curseur:
            curseur.execute(migration_periode.REMPLIR)
        self.assertEqual(dict(Scrutin.objects.values_list("identifiant_source", "periode")), attendus)
