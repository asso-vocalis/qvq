"""
Tâches d'import AN « législature courante » et « législatures antérieures » :
un seul corps (_importer_votes_an, _importer_scrutins_an,
_importer_roles_legislatifs_an), chaque tâche ne choisit que ses
législatures. Sur base réelle (upsert en masse), réseau simulé.
"""
from datetime import date
from unittest import mock

from django.test import TestCase

from apps.elus.models import Elu
from apps.scrutins import tasks as taches_scrutins
from apps.scrutins.models import Scrutin
from apps.votes import tasks as taches_votes
from apps.votes.models import Vote
from integrations import assemblee_nationale as an


def _scrutin_source(uid, acteur):
    return {
        "uid": uid,
        "ventilationVotes": {"organe": {"groupes": {"groupe": {
            "organeRef": "PO1",
            "vote": {"decompteNominatif": {"pour": {"votant": [{"acteurRef": acteur}]},
                                           "contre": None, "abstentions": None, "nonVotants": None}},
        }}}},
    }


class TachesAnParLegislatureTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.elu = Elu.objects.create(nom="Dupont", prenom="Anne", chambre="AN", identifiant_source="PA1")
        for uid in ("VTANR5L17V1", "VTANR5L16V1"):
            Scrutin.objects.create(titre=uid, chambre="AN", date_scrutin=date(2026, 1, 10), identifiant_source=uid)

    def _archives(self, legislature):
        # Une archive par législature : le scrutin de cette législature, plus
        # un scrutin encore inconnu en base (compté comme ignoré).
        return iter([_scrutin_source(f"VTANR5L{legislature}V1", "PA1"),
                     _scrutin_source(f"VTANR5L{legislature}V999", "PA1")])

    def test_votes_courants_ne_lisent_que_la_legislature_courante(self):
        with mock.patch.object(an, "iter_scrutins", side_effect=self._archives) as iter_scrutins:
            resultat = taches_votes.importer_votes_depuis_source.apply().get()
        iter_scrutins.assert_called_once_with(an.LEGISLATURE)
        self.assertEqual(resultat, {"status": "ok", "votes": 1, "scrutins_ignores": 1})
        self.assertEqual(Vote.objects.get().scrutin.identifiant_source, f"VTANR5L{an.LEGISLATURE}V1")

    def test_votes_anterieurs_lisent_chaque_legislature_anterieure(self):
        with mock.patch.object(an, "iter_scrutins", side_effect=self._archives) as iter_scrutins, \
                mock.patch.object(an, "LEGISLATURES_ANTERIEURES", ["15", "16"]):
            resultat = taches_votes.importer_votes_legislatures_anterieures.apply().get()
        self.assertEqual([appel.args for appel in iter_scrutins.call_args_list], [("15",), ("16",)])
        # 15e : rien en base (2 ignorés) ; 16e : 1 vote, 1 ignoré.
        self.assertEqual(resultat, {"status": "ok", "votes": 1, "scrutins_ignores": 3})

    def test_scrutins_et_roles_choisissent_leurs_legislatures(self):
        cas = [
            ("iter_scrutins", taches_scrutins.importer_scrutins_depuis_source, [(an.LEGISLATURE,)]),
            ("iter_scrutins", taches_scrutins.importer_scrutins_legislatures_anterieures, [("15",), ("16",)]),
            ("iter_dossiers_legislatifs", taches_scrutins.importer_roles_legislatifs_depuis_source,
             [(an.LEGISLATURE,)]),
            ("iter_dossiers_legislatifs", taches_scrutins.importer_roles_legislatifs_legislatures_anterieures,
             [("15",), ("16",)]),
        ]
        for iterateur, tache, appels_attendus in cas:
            with self.subTest(tache=tache.name), \
                    mock.patch.object(an, iterateur, return_value=iter([])) as simule, \
                    mock.patch.object(an, "LEGISLATURES_ANTERIEURES", ["15", "16"]):
                self.assertEqual(tache.apply().get()["status"], "ok")
                self.assertEqual([appel.args for appel in simule.call_args_list], appels_attendus)
