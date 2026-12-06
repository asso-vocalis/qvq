"""Frise du parcours d'une loi (frise_loi.py), sur des étapes simulées."""
from datetime import date

from django.test import SimpleTestCase

from apps.scrutins.models import EtapeLoi, Loi

from .frise_loi import frise
from .views.lois import LoiDetailView

AUJOURD_HUI = date(2026, 12, 4)


def _etape(code, jour, libelle="", organe="", conclusion="", texte="", chambre=None, phase="1ère lecture"):
    etape = EtapeLoi(
        code_acte=code,
        libelle=libelle or code,
        phase=phase,
        chambre={"AN": "AN", "SN": "SENAT"}.get(code[:2], "") if chambre is None else chambre,
        organe=organe,
        date=jour,
        conclusion=conclusion,
        texte=texte,
    )
    return etape


def _frise(etapes, statut):
    return frise(LoiDetailView.parcours(etapes, AUJOURD_HUI), statut)


class FriseLoiTests(SimpleTestCase):
    # Projet de loi de finances (forme du PLF 2027) : nomination d'un
    # rapporteur avant le dépôt, commissions au fond et pour avis, séances,
    # rejet, puis transmission au Sénat.
    ETAPES = [
        _etape("AN1-COM-AVIS-NOMIN", date(2026, 6, 10), organe="Défense"),
        _etape("AN1-DEPOT", date(2026, 10, 1), texte="PRJLANR5L17B3210"),
        _etape("AN1-COM-FOND-SAISIE", date(2026, 10, 1), organe="Finances"),
        _etape("AN1-COM-AVIS-REUNION", date(2026, 10, 6), organe="Affaires étrangères"),
        _etape("AN1-COM-FOND-REUNION", date(2026, 10, 7), organe="Finances"),
        _etape("AN1-DEBATS-SEANCE", date(2026, 10, 13)),
        _etape("AN1-DEBATS-SEANCE", date(2026, 10, 14)),
        _etape("AN1-DEBATS-DEC", date(2026, 11, 4), conclusion="rejeté", texte="PRJLANR5L17BTA0362"),
        _etape("AN1-COM-FOND-REUNION", date(2026, 11, 4), organe="Finances"),
        _etape("SN1-DEPOT", date(2026, 11, 19), texte="PRJLSNR5S499B0155"),
        _etape("SN1-COM-FOND-SAISIE", date(2026, 11, 19), organe="Commission des finances"),
    ]

    def test_depot_a_son_etape_avec_ce_qui_le_precede(self):
        depot = _frise(self.ETAPES, Loi.STATUT_EN_COMMISSION)[0]

        self.assertEqual(depot["titre"], "Dépôt")
        self.assertEqual([m["titre"] for m in depot["moments"]], ["Avant le dépôt", "AN1-DEPOT"])
        self.assertEqual(depot["nombre"], 2)
        self.assertEqual(depot["texte"].texte, "PRJLANR5L17B3210")

    def test_sous_etapes_regroupees_par_moment(self):
        lecture = _frise(self.ETAPES, Loi.STATUT_EN_COMMISSION)[1]

        self.assertEqual(
            [(m["titre"], m["nombre"]) for m in lecture["moments"]],
            [
                ("Finances (saisie au fond)", 3),
                ("Commissions saisies pour avis", 1),
                ("Débat en séance publique", 2),
                ("AN1-DEBATS-DEC", 1),
            ],
        )
        self.assertEqual(lecture["nombre"], 7)
        self.assertEqual(lecture["etat"], "rejetee")
        self.assertEqual(lecture["texte"].libelle_texte, "Texte rejeté n° 362")

    def test_passage_d_une_chambre_a_l_autre_note_des_deux_cotes(self):
        noeuds = _frise(self.ETAPES, Loi.STATUT_EN_COMMISSION)

        self.assertEqual(noeuds[1]["depart"], "au Sénat")
        self.assertEqual(noeuds[2]["arrivee"], "au Sénat")
        self.assertEqual(noeuds[0]["depart"], "")

    def test_texte_en_cours_ouvre_son_etape_et_annonce_la_suite(self):
        noeuds = _frise(self.ETAPES, Loi.STATUT_EN_COMMISSION)

        self.assertEqual(
            [(n["titre"], n["etat"]) for n in noeuds],
            [
                ("Dépôt", "franchie"),
                ("1ère lecture", "rejetee"),
                ("1ère lecture", "en_cours"),
                ("Commission mixte paritaire", "a_venir"),
                ("Conseil constitutionnel", "a_venir"),
                ("Promulgation", "a_venir"),
            ],
        )
        self.assertEqual([n["ouvert"] for n in noeuds], [False, False, True, False, False, False])
        self.assertEqual([n["numero"] for n in noeuds], [1, 2, 3, 4, 5, 6])

    def test_texte_dans_une_seule_chambre_attend_l_autre(self):
        etapes = [
            _etape("AN1-DEPOT", date(2026, 1, 5)),
            _etape("AN1-COM-FOND-SAISIE", date(2026, 1, 5), organe="Lois"),
        ]

        noeuds = _frise(etapes, Loi.STATUT_EN_COMMISSION)

        self.assertEqual(noeuds[2]["titre"], "1ère lecture")
        self.assertEqual(noeuds[2]["code_chambre"], "SENAT")
        self.assertEqual(noeuds[2]["etat"], "a_venir")

    def test_texte_promulgue_n_annonce_plus_rien(self):
        etapes = [
            _etape("AN1-DEPOT", date(2025, 1, 5)),
            _etape("AN1-DEBATS-DEC", date(2025, 2, 5), conclusion="adoptée"),
            _etape("SN1-DEPOT", date(2025, 2, 6)),
            _etape("SN1-DEBATS-DEC", date(2025, 3, 5), conclusion="adoptée sans modification"),
            _etape("PROM-PUB", date(2025, 3, 20), chambre="", phase="Promulgation de la loi"),
        ]

        noeuds = _frise(etapes, Loi.STATUT_PROMULGUEE)

        self.assertEqual([n["titre"] for n in noeuds][-1], "Promulgation de la loi")
        self.assertFalse(any(n["a_venir"] for n in noeuds))
        self.assertFalse(any(n["ouvert"] for n in noeuds))

    def test_loi_adoptee_attend_conseil_et_promulgation(self):
        etapes = [
            _etape("AN1-DEPOT", date(2025, 1, 5)),
            _etape("AN1-DEBATS-DEC", date(2025, 2, 5), conclusion="adoptée"),
            _etape("SN1-DEBATS-DEC", date(2025, 3, 5), conclusion="modifiée"),
        ]

        noeuds = _frise(etapes, Loi.STATUT_ADOPTEE)

        self.assertEqual(noeuds[2]["etat"], "modifiee")
        self.assertEqual(
            [n["titre"] for n in noeuds if n["a_venir"]], ["Conseil constitutionnel", "Promulgation"]
        )
