"""Rattachement des mandats locaux aux parlementaires, sur une vraie base."""
from datetime import date

from django.test import TestCase

from apps.elus.models import Elu

from .models import EluTerritorial
from .tasks import rattacher_elus_territoriaux_aux_parlementaires

NAISSANCE = date(1994, 8, 12)
DERNIER_IMPORT = date(2026, 11, 1)


def _local(cle, **champs):
    valeurs = {
        "echelon": "COMMUNE",
        "nom": "ESSAI",
        "prenom": "Élodie",
        "date_naissance": NAISSANCE,
        "commune_nom": "Rennes",
        "derniere_vue_le": DERNIER_IMPORT,
        **champs,
    }
    return EluTerritorial.objects.create(identifiant_source=cle, **valeurs)


class RattachementMandatsLocauxTests(TestCase):
    def setUp(self):
        self.elu = Elu.objects.create(
            nom="Essai", prenom="Elodie", chambre="AN", identifiant_source="PA1",
            mandat_en_cours=True, date_naissance=NAISSANCE,
        )

    def _mandats(self):
        resultat = rattacher_elus_territoriaux_aux_parlementaires()
        return resultat, set(self.elu.mandats_locaux.values_list("identifiant_source", flat=True))

    def test_meme_personne_seulement(self):
        _local("commune")
        _local("epci", echelon="EPCI")
        _local("homonyme", date_naissance=date(1950, 1, 1))
        _local("sans-date", date_naissance=None)
        _local("autre-prenom", prenom="Peter")
        resultat, mandats = self._mandats()
        self.assertEqual(mandats, {"commune", "epci"})
        self.assertEqual(resultat["lies"], 2)

    def test_ligne_absente_du_dernier_import(self):
        _local("perime", derniere_vue_le=date(2026, 8, 1))
        _local("recent")
        self.assertEqual(self._mandats()[1], {"recent"})

    def test_lien_retire_a_la_fin_du_mandat_national(self):
        _local("commune")
        self._mandats()
        autre = Elu.objects.create(
            nom="Autre", prenom="Elu", chambre="AN", identifiant_source="PA2",
            mandat_en_cours=True, date_naissance=date(1960, 1, 1),
        )
        Elu.objects.filter(pk=self.elu.pk).update(mandat_en_cours=False)
        resultat, mandats = self._mandats()
        self.assertEqual((mandats, resultat["delies"]), (set(), 1))
        # Sans aucun parlementaire rapprochable, rien n'est modifié.
        EluTerritorial.objects.update(elu=autre)
        Elu.objects.update(mandat_en_cours=False)
        self.assertEqual(rattacher_elus_territoriaux_aux_parlementaires()["delies"], 0)
        self.assertEqual(autre.mandats_locaux.count(), 1)
