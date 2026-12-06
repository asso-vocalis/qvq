from datetime import date
from unittest import mock

from django.test import SimpleTestCase, TestCase

from integrations import oeil
from integrations import parlement_europeen as pe
from integrations import senat as sn

from .models import SUFFIXE_VOTE_FINAL_UE, EtapeLoi, Loi, RoleLoi, Scrutin
from .tasks.an import an_loi_depuis_dossier, scrutin_depuis_source, scrutins_lies_a_dossier
from .tasks.etapes import (
    _importer_etapes,
    chambre_depuis_code_acte,
    etapes_completees,
    est_loi_examinee,
    etapes_depuis_dossier,
    nom_organe_pour_etape,
    statut_depuis_etapes,
)
from .tasks.exposes import (
    choisir_dossier,
    choisir_expose,
    fiche_amendement,
    numero_amendement_depuis_titre,
    numero_court_amendement,
)
from .tasks.parlement_europeen import (
    exercice_amendement_budget_pe,
    loi_depuis_procedure_pe,
    partie_votee_pe,
    scrutin_depuis_decision_pe,
    titre_scrutin_pe,
)
from .tasks.roles import roles_depuis_dossier
from .tasks.senat import (
    ORDRE_COMPLEMENT_DOSLEG,
    _nom_elu_sans_particule,
    complements_dosleg,
    etapes_depuis_dossier_dosleg,
    importer_etapes_lois_depuis_senat,
    scrutin_depuis_source_senat,
    senat_loi_depuis_dossier,
)


class ScrutinDepuisSourceTests(SimpleTestCase):
    def test_titre_trop_long_est_tronque(self):
        # Scrutin réel de la 16e législature (VTANR5L16V2390, 19 juillet 2023,
        # ratification de deux conventions internationales) : titre de 714
        # caractères, découvert en lançant l'import historique en production
        # (jamais rencontré sur la 17e législature, d'où l'absence de ce test
        # avant cette découverte).
        titre_long = (
            "l'ensemble du projet de loi autorisant l’approbation de l’accord "
            "entre le Gouvernement de la République française et le "
            "Gouvernement de la République du Sénégal sur l’octroi de "
            "l’autorisation d’exercer une activité professionnelle aux "
            "personnes à charge des agents des missions officielles de "
            "chaque État dans l’autre, signé à Paris le 7 septembre 2021, et "
            "de l’accord entre le Gouvernement de la République française et "
            "le Gouvernement de la République démocratique socialiste de Sri "
            "Lanka relatif à l’autorisation d’exercice d’une activité "
            "professionnelle salariée par les membres de la famille des "
            "agents des missions officielles de chaque État dans l’autre, "
            "signé à Paris le 23 février 2022 (première lecture)."
        )
        self.assertGreater(len(titre_long), 500)
        scrutin = {
            "uid": "VTANR5L16V2390",
            "numero": "2390",
            "legislature": "16",
            "sort": {"code": "adopté"},
            "titre": titre_long,
            "demandeur": {"texte": "Présidente du groupe \"Renaissance\""},
            "dateScrutin": "2023-07-19",
        }

        _, defaults = scrutin_depuis_source(scrutin)

        self.assertEqual(len(defaults["titre"]), 500)
        self.assertTrue(defaults["titre"].endswith("…"))
        # Législature lue dans le champ de la source, pas dans l'uid.
        self.assertEqual(defaults["periode"], "16")
        self.assertEqual(defaults["titre"][:-1], titre_long[:499])
        # description reste le texte du demandeur, jamais écrasé par le titre.
        self.assertEqual(defaults["description"], "Présidente du groupe \"Renaissance\"")

    def test_titre_normal_n_est_pas_modifie(self):
        scrutin = {
            "uid": "VTANR5L17V1",
            "numero": "1",
            "legislature": "17",
            "sort": {"code": "rejeté"},
            "titre": "la motion de censure",
            "demandeur": {},
            "dateScrutin": "2024-07-20",
        }

        _, defaults = scrutin_depuis_source(scrutin)

        self.assertEqual(defaults["titre"], "la motion de censure")

    def test_type_de_scrutin(self):
        cas = [
            ({"codeTypeVote": "SPO", "libelleTypeVote": "scrutin public ordinaire"}, "ORDINAIRE"),
            ({"codeTypeVote": "SPS", "libelleTypeVote": "scrutin public solennel"}, "SOLENNEL"),
            # Libellé trompeur constaté dans la source (15e/16e législatures) :
            # seul le code distingue une motion de censure.
            ({"codeTypeVote": "MOC", "libelleTypeVote": "scrutin public solennel"}, "MOTION_CENSURE"),
            ({"codeTypeVote": "XYZ"}, ""),
            (None, ""),
        ]
        for type_vote, attendu in cas:
            with self.subTest(type_vote=type_vote):
                scrutin = {
                    "uid": "VTANR5L17V1",
                    "numero": "1",
                    "legislature": "17",
                    "sort": {"code": "adopté"},
                    "titre": "l'ensemble du projet de loi",
                    "dateScrutin": "2025-01-01",
                    "typeVote": type_vote,
                }
                _, defaults = scrutin_depuis_source(scrutin)
                self.assertEqual(defaults["type_scrutin"], attendu)


class ScrutinDepuisDecisionPeTests(SimpleTestCase):
    # Échantillon réel (simplifié) de
    # data.europarl.europa.eu/api/v2/events/MTG-PL-2025-01-20-DEC-171427,
    # récupéré lors du cadrage du connecteur PE.
    _DECISION_REJETEE = {
        "type": "Vote",
        "activity_id": "MTG-PL-2025-01-20-DEC-171427",
        "activity_start_date": "2025-01-20T17:17:17+01:00",
        "decision_method": "def/ep-decision-methods/VOTE_ELECTRONIC_ROLLCALL",
        "decision_outcome": "def/ep-statuses/REJECTED",
        "activity_label": {
            "fr": "Ordre du jour de mercredi - Demande du groupe The Left",
            "en": "Wednesday’s agenda – Request by The Left Group",
        },
        "had_voter_favor": ["person/1"],
        "had_voter_against": ["person/2"],
        "had_voter_abstention": [],
    }

    def test_construit_identifiant_et_defaults_depuis_une_fixture_reelle(self):
        identifiant_source, defaults = scrutin_depuis_decision_pe(self._DECISION_REJETEE)

        self.assertEqual(identifiant_source, "UE-MTG-PL-2025-01-20-DEC-171427")
        self.assertEqual(
            defaults,
            {
                "titre": "Ordre du jour de mercredi - Demande du groupe The Left",
                "description": "Ordre du jour de mercredi - Demande du groupe The Left",
                "chambre": "UE",
                "date_scrutin": "2025-01-20",
                "resultat": Scrutin.RESULTAT_REJETE,
                "url_source": (
                    "https://www.europarl.europa.eu/doceo/document/PV-10-2025-01-20-RCV_FR.html"
                ),
            },
        )

    def test_none_si_pas_un_vote_nominatif_electronique(self):
        decision_main_levee = {**self._DECISION_REJETEE, "decision_method": "def/ep-decision-methods/VOTE_SHOW_OF_HANDS"}

        self.assertIsNone(scrutin_depuis_decision_pe(decision_main_levee))

    def test_none_si_type_decision_pas_vote(self):
        # Bug réel constaté en production (MTG-PL-2024-09-19-DEC-169659) :
        # un item de vote peut référencer un objet "type": "Decision" (sort
        # d'un paragraphe/amendement précis, ex: "§18", "LAPSED"), pas un
        # "Vote" — même decision_method que les vrais votes nominatifs, mais
        # sans aucune liste de votants ni activity_start_date (KeyError avant
        # ce filtre).
        decision_procedurale = {
            "type": "Decision",
            "activity_id": "MTG-PL-2024-09-19-DEC-169659",
            "decision_method": "def/ep-decision-methods/VOTE_ELECTRONIC_ROLLCALL",
            "decision_outcome": "def/ep-statuses/LAPSED",
            "activity_label": {"fr": "§ 18"},
            "was_motivated_by": ["eli/dl/event/MTG-PL-2024-09-19-VOT-ITM-959974-RCV-2"],
            # Pas de "activity_start_date" dans la source réelle pour ce cas.
        }

        self.assertIsNone(scrutin_depuis_decision_pe(decision_procedurale))

    def test_resultat_adopte(self):
        decision_adoptee = {**self._DECISION_REJETEE, "decision_outcome": "def/ep-statuses/ADOPTED"}

        _, defaults = scrutin_depuis_decision_pe(decision_adoptee)

        self.assertEqual(defaults["resultat"], Scrutin.RESULTAT_ADOPTE)

    def test_titre_trop_long_est_tronque(self):
        titre_long = "x" * 600
        decision = {**self._DECISION_REJETEE, "activity_label": {"fr": titre_long}}

        _, defaults = scrutin_depuis_decision_pe(decision)

        self.assertEqual(len(defaults["titre"]), 500)
        self.assertTrue(defaults["titre"].endswith("…"))

    def test_repli_sur_mul_si_pas_de_titre_fr(self):
        decision = {**self._DECISION_REJETEE, "activity_label": {"mul": "titre multilingue"}}

        _, defaults = scrutin_depuis_decision_pe(decision)

        self.assertEqual(defaults["titre"], "titre multilingue")


class SenatLoiDepuisDossierTests(SimpleTestCase):
    def test_construit_identifiant_et_defaults(self):
        identifiant_source, defaults = senat_loi_depuis_dossier(
            "pjlf2025", "Loi de finances pour 2025"
        )

        self.assertEqual(identifiant_source, "pjlf2025")
        self.assertEqual(
            defaults,
            {
                "titre": "Loi de finances pour 2025",
                "chambre": "SENAT",
                "url_source": "https://www.senat.fr/dossier-legislatif/pjlf2025.html",
            },
        )


class ScrutinDepuisSourceSenatTests(SimpleTestCase):
    def test_construit_identifiant_et_defaults_depuis_une_fixture_reelle(self):
        # Échantillon réel de la page détail du scrutin n°100, session
        # 2024-2025 (senat.fr/scrutin-public/2024/scr2024-100.html),
        # récupéré lors de la conception du connecteur Sénat : 136 pour /
        # 203 contre / 1 abstention / 7 n'ont pas pris part, rejeté.
        detail = {
            "date": date(2024, 11, 30),
            "objet": "sur les amendements identiques n° I-77 rectifié...",
            "resultat_libelle": "rejete",
        }

        identifiant_source, defaults = scrutin_depuis_source_senat("2024", "100", detail)

        self.assertEqual(identifiant_source, "senat-2024-100")
        self.assertEqual(
            defaults,
            {
                "titre": "sur les amendements identiques n° I-77 rectifié...",
                "description": "sur les amendements identiques n° I-77 rectifié...",
                "chambre": "SENAT",
                "periode": "2024",
                "date_scrutin": date(2024, 11, 30),
                "resultat": Scrutin.RESULTAT_REJETE,
                "url_source": (
                    "https://www.senat.fr/scrutin-public/2024/scr2024-100.html"
                ),
            },
        )

    def test_resultat_libelle_inconnu_laisse_resultat_vide(self):
        detail = {"date": date(2024, 1, 1), "objet": "objet", "resultat_libelle": ""}

        _, defaults = scrutin_depuis_source_senat("2024", "1", detail)

        self.assertEqual(defaults["resultat"], "")

    def test_objet_trop_long_est_tronque_dans_le_titre_mais_pas_la_description(self):
        objet = "x" * 600

        _, defaults = scrutin_depuis_source_senat(
            "2024", "1", {"date": date(2024, 1, 1), "objet": objet, "resultat_libelle": ""}
        )

        self.assertEqual(len(defaults["titre"]), 500)
        self.assertTrue(defaults["titre"].endswith("…"))
        self.assertEqual(defaults["description"], objet)


class RolesDepuisDossierTests(SimpleTestCase):
    def test_extrait_auteurs_et_rapporteurs_depuis_une_fixture_reelle(self):
        # Échantillon réel (simplifié aux champs exploités) du dossier
        # DLR5L17N53259, "amo" archive "dossiers législatifs" de l'AN,
        # récupéré lors de la conception de cette fonction : 2 signataires
        # (initiateur.acteurs.acteur, en liste) et un rapporteur nommé à
        # l'étape AN puis un autre à l'étape Sénat (SN1) — ce dernier n'est
        # PAS filtré ici : c'est l'appelant (voir
        # importer_roles_legislatifs_depuis_source) qui ne retient que les
        # acteurRef résolvant vers un Elu(chambre="AN") existant.
        dossier = {
            "uid": "DLR5L17N53259",
            "initiateur": {
                "acteurs": {
                    "acteur": [
                        {"acteurRef": "PA643210", "mandatRef": "PM873637"},
                        {"acteurRef": "PA721836", "mandatRef": "PM873664"},
                    ]
                }
            },
            "actesLegislatifs": {
                "acteLegislatif": {
                    "codeActe": "AN1",
                    "actesLegislatifs": {
                        "acteLegislatif": [
                            {
                                "codeActe": "AN1-COM",
                                "actesLegislatifs": {
                                    "acteLegislatif": {
                                        "codeActe": "AN1-COM-FOND",
                                        "actesLegislatifs": {
                                            "acteLegislatif": {
                                                "codeActe": "AN1-COM-FOND-NOMIN",
                                                "rapporteurs": {
                                                    "rapporteur": {
                                                        "acteurRef": "PA794030",
                                                        "typeRapporteur": "rapporteur",
                                                    }
                                                },
                                            }
                                        },
                                    }
                                },
                            },
                            {
                                "codeActe": "SN1-COM-FOND-NOMIN",
                                "rapporteurs": {
                                    "rapporteur": {
                                        "acteurRef": "PA736186",
                                        "typeRapporteur": "rapporteur",
                                    }
                                },
                            },
                        ]
                    },
                }
            },
        }

        roles = roles_depuis_dossier(dossier)

        self.assertCountEqual(
            roles,
            [
                {"identifiant_source_elu": "PA643210", "role": RoleLoi.ROLE_AUTEUR},
                {"identifiant_source_elu": "PA721836", "role": RoleLoi.ROLE_AUTEUR},
                {"identifiant_source_elu": "PA794030", "role": RoleLoi.ROLE_RAPPORTEUR},
                {"identifiant_source_elu": "PA736186", "role": RoleLoi.ROLE_RAPPORTEUR},
            ],
        )

    def test_projet_de_loi_gouvernemental_n_a_pas_d_auteur(self):
        # initiateur.organes (Gouvernement), pas initiateur.acteurs : aucun
        # acteur nommé à rattacher comme auteur.
        dossier = {
            "uid": "DLR5L17N50552",
            "initiateur": {"organes": {"organe": {"organeRef": {"uid": "PO848279"}}}},
            "actesLegislatifs": None,
        }

        self.assertEqual(roles_depuis_dossier(dossier), [])

    def test_type_rapporteur_non_reconnu_est_ignore(self):
        dossier = {
            "uid": "DLR5LXXX",
            "actesLegislatifs": {
                "acteLegislatif": {
                    "codeActe": "AN1",
                    "rapporteurs": {
                        "rapporteur": {"acteurRef": "PA1", "typeRapporteur": "porte-parole"}
                    },
                }
            },
        }

        self.assertEqual(roles_depuis_dossier(dossier), [])

    def test_dossier_sans_initiateur_ni_actes_ne_leve_pas(self):
        self.assertEqual(roles_depuis_dossier({"uid": "DLR5LYYY"}), [])


class ScrutinsLiesADossierTests(SimpleTestCase):
    def test_extrait_voteref_direct_et_imbrique(self):
        # Échantillon réel (simplifié aux champs exploités) : le champ
        # voteRef d'un acte de type Décision ("...-DEBATS-DEC") a été observé
        # en base sous les deux formes présentes dans cette même archive
        # (scalaire direct OU imbriqué sous voteRefs.voteRef selon l'étape),
        # combinées ici pour couvrir les deux en un seul test — découvert en
        # cherchant comment relier un scrutin à son dossier pour les
        # législatures 14e-16e, dépourvues de l'annotation directe
        # objet.dossierLegislatif (voir loi_depuis_scrutin).
        dossier = {
            "uid": "DLR5L15N44963",
            "actesLegislatifs": {
                "acteLegislatif": {
                    "codeActe": "AN1-DEBATS-DEC",
                    "voteRefs": {"voteRef": "VTANR5L16V907"},
                    "actesLegislatifs": {
                        "acteLegislatif": {
                            "codeActe": "SN1-DEBATS-DEC",
                            "voteRef": "VTANR5L15V450",
                        }
                    },
                }
            },
        }

        self.assertEqual(
            scrutins_lies_a_dossier(dossier),
            {"VTANR5L16V907", "VTANR5L15V450"},
        )

    def test_dossier_sans_acte_de_decision_renvoie_ensemble_vide(self):
        dossier = {
            "uid": "DLR5L17N1",
            "actesLegislatifs": {
                "acteLegislatif": {"codeActe": "AN1-DEPOT", "voteRef": None, "voteRefs": None}
            },
        }

        self.assertEqual(scrutins_lies_a_dossier(dossier), set())

    def test_dossier_sans_actes_legislatifs_ne_leve_pas(self):
        self.assertEqual(scrutins_lies_a_dossier({"uid": "DLR5LZZZ"}), set())


class AnLoiDepuisDossierTests(SimpleTestCase):
    def test_construit_identifiant_et_defaults(self):
        # Échantillon réel, dossier DLR5L16N48714 (archive "dossiers
        # législatifs", législature 16), récupéré lors de la conception de
        # cette fonction.
        dossier = {
            "uid": "DLR5L16N48714",
            "legislature": "16",
            "titreDossier": {
                "titre": (
                    "Suspension de l’aide publique au développement française en "
                    "Cisjordanie et dans la bande de Gaza"
                ),
            },
        }

        identifiant_source, defaults = an_loi_depuis_dossier(dossier)

        self.assertEqual(identifiant_source, "DLR5L16N48714")
        self.assertEqual(
            defaults,
            {
                "titre": (
                    "Suspension de l’aide publique au développement française en "
                    "Cisjordanie et dans la bande de Gaza"
                ),
                "chambre": "AN",
                "url_source": (
                    "https://www.assemblee-nationale.fr/dyn/16/dossiers/DLR5L16N48714"
                ),
                "nature": "",
            },
        )

    def test_nature_lue_dans_la_procedure(self):
        dossier = {
            "uid": "DLR5L17N54629",
            "legislature": "17",
            "titreDossier": {"titre": "Projet de loi de finances pour 2027"},
            "procedureParlementaire": {"code": "3", "libelle": "Projet de loi de finances de l'année"},
        }

        _, defaults = an_loi_depuis_dossier(dossier)

        self.assertEqual(defaults["nature"], "Projet de loi de finances de l'année")

    def test_titre_absent_replie_sur_identifiant(self):
        dossier = {"uid": "DLR5L17N1", "legislature": "17", "titreDossier": None}

        _, defaults = an_loi_depuis_dossier(dossier)

        self.assertEqual(defaults["titre"], "DLR5L17N1")

    def test_titre_trop_long_est_tronque(self):
        dossier = {
            "uid": "DLR5L17N99999",
            "legislature": "17",
            "titreDossier": {"titre": "Ratification de la convention " + "x" * 600},
        }

        _, defaults = an_loi_depuis_dossier(dossier)

        self.assertEqual(len(defaults["titre"]), 500)
        self.assertTrue(defaults["titre"].endswith("…"))

class RolesDepuisTexteSenatTests(SimpleTestCase):
    def test_extrait_un_auteur_unique(self):
        # Échantillon réel (ppl23-235) : proposition de loi à un seul
        # signataire nommé, le reste des cosignataires n'étant jamais
        # nommé individuellement ("et plusieurs de ses collègues").
        texte = (
            "Dépôt au Sénat Texte n° 235 (2023-2024) de M. Philippe TABAROT "
            "et plusieurs de ses collègues, déposé au Sénat le 28 décembre 2023"
        )

        self.assertEqual(
            sn.roles_depuis_texte(texte),
            [{"prenom": "Philippe", "nom": "TABAROT", "role": "auteur"}],
        )

    def test_extrait_plusieurs_auteurs_avec_civilite_plurielle(self):
        # Échantillon réel (ppl23-263) : "MM." porte sur les 4 noms suivants,
        # pas seulement le premier.
        texte = (
            "Dépôt au Sénat Texte n° 263 (2023-2024) de Mme Françoise GATEL , "
            "MM. Mathieu DARNAUD , François-Noël BUFFET , Bruno RETAILLEAU , "
            "Hervé MARSEILLE et plusieurs de leurs collègues, déposé au Sénat "
            "le 18 janvier 2024"
        )

        self.assertEqual(
            sn.roles_depuis_texte(texte),
            [
                {"prenom": "Françoise", "nom": "GATEL", "role": "auteur"},
                {"prenom": "Mathieu", "nom": "DARNAUD", "role": "auteur"},
                {"prenom": "François-Noël", "nom": "BUFFET", "role": "auteur"},
                {"prenom": "Bruno", "nom": "RETAILLEAU", "role": "auteur"},
                {"prenom": "Hervé", "nom": "MARSEILLE", "role": "auteur"},
            ],
        )

    def test_ignore_le_depot_cote_assemblee_nationale(self):
        # Échantillon réel (ppl22-747) : un dossier examiné aussi à l'AN
        # porte un "Texte n°" pour son dépôt là-bas, sans suffixe de
        # session et "à l'Assemblée Nationale" — ne doit produire aucun
        # auteur (ce n'est pas la portée de ce connecteur, voir
        # apps.scrutins.tasks.importer_roles_legislatifs_depuis_source pour
        # le pendant AN).
        texte = (
            "Texte n° 1175 de MM. Frédéric VALLETOUX, Laurent MARCANGELI et "
            "Mme Aurore BERGÉ, déposé à l'Assemblée Nationale le 28 avril 2023"
        )

        self.assertEqual(sn.roles_depuis_texte(texte), [])

    def test_extrait_rapporteur_et_rapporteur_pour_avis(self):
        # Échantillon réel (pjl22-607).
        texte = (
            "Travaux de commission Rapport n° 87 (2023-2024) de M. Laurent "
            "SOMON , déposé le 8 novembre 2023 Commission des finances, "
            "saisie pour avis Avis n° 90 (2023-2024) de M. Fabien GENET , "
            "déposé le 9 novembre 2023"
        )

        self.assertEqual(
            sn.roles_depuis_texte(texte),
            [
                {"prenom": "Laurent", "nom": "SOMON", "role": "rapporteur"},
                {"prenom": "Fabien", "nom": "GENET", "role": "rapporteur pour avis"},
            ],
        )

    def test_ignore_un_rapport_de_commission_mixte_paritaire_mixte_an_senat(self):
        # Échantillon réel (pjl23-639) : rapport de CMP mêlant sénateurs et
        # députés sous un même numéro suffixé session — ignoré en entier
        # plutôt que de risquer d'attribuer le mauvais rôle à la mauvaise
        # chambre (voir la docstring de roles_depuis_texte).
        texte = (
            "Commission mixte paritaire (accord) Travaux de commission "
            "Rapport n° 355 (2024-2025) de MM. Laurent DUPLOMB , sénateur, "
            "Franck MENONVILLE , sénateur, Mme Nicole LE PEIH, députée et "
            "M. Pascal LECAMP, député, fait au nom de la commission mixte "
            "paritaire"
        )

        self.assertEqual(sn.roles_depuis_texte(texte), [])

    def test_nom_compose_sans_particule_reste_intact(self):
        # Le Sénat affiche le nom sans particule de tête ("LA PROVÔTÉ", pas
        # "DE LA PROVÔTÉ") : "La"/"Provôté" doivent tous deux être reconnus
        # comme faisant partie du nom (tous deux en MAJUSCULES dans la
        # source), pas seulement le dernier mot.
        texte = "Rapport n° 12 (2023-2024) de Mme Sonia LA PROVÔTÉ , déposé le 1 janvier 2024"

        self.assertEqual(
            sn.roles_depuis_texte(texte),
            [{"prenom": "Sonia", "nom": "LA PROVÔTÉ", "role": "rapporteur"}],
        )

    def test_aucun_motif_reconnu_renvoie_liste_vide(self):
        self.assertEqual(sn.roles_depuis_texte("Une page sans aucun de ces motifs."), [])


class NomEluSansParticuleTests(SimpleTestCase):
    def test_particule_de_retiree(self):
        self.assertEqual(_nom_elu_sans_particule("de La Provôté"), "La Provôté")

    def test_particule_d_apostrophe_retiree(self):
        self.assertEqual(_nom_elu_sans_particule("d'Ornano"), "Ornano")

    def test_nom_sans_particule_inchange(self):
        self.assertEqual(_nom_elu_sans_particule("Dupont"), "Dupont")


def _acte(uid, code, libelle, date_acte=None, enfants=None, **champs):
    """Acte législatif au format de l'archive "dossiers législatifs" de l'AN
    (champs exploités seulement), pour les tests ci-dessous."""
    return {
        "uid": uid,
        "codeActe": code,
        "libelleActe": {"nomCanonique": libelle},
        "dateActe": date_acte,
        "actesLegislatifs": {"acteLegislatif": enfants} if enfants else None,
        **champs,
    }


def _etape(code, jour, conclusion="", chambre=None):
    """Étape au format de sortie d'etapes_depuis_dossier, pour tester
    statut_depuis_etapes sans reconstruire un arbre source complet."""
    return {
        "code_acte": code,
        "date": date(2026, 1, jour),
        "conclusion": conclusion,
        "chambre": chambre_depuis_code_acte(code) if chambre is None else chambre,
    }


class EtapesDepuisDossierTests(SimpleTestCase):
    # Structure réelle (simplifiée) d'un dossier de la 17e législature : les
    # nœuds de regroupement ("1ère lecture", "Travaux des commissions"...)
    # n'ont pas de date, seules leurs feuilles en ont une.
    DOSSIER = {
        "uid": "DLR5L17N52787",
        "procedureParlementaire": {"code": "2", "libelle": "Proposition de loi ordinaire"},
        "actesLegislatifs": {
            "acteLegislatif": _acte(
                "L17-AN1",
                "AN1",
                "1ère lecture (1ère assemblée saisie)",
                enfants=[
                    _acte(
                        "L17-DEPOT",
                        "AN1-DEPOT",
                        "1er dépôt d'une initiative.",
                        "2025-11-04T00:00:00.000+01:00",
                    ),
                    _acte(
                        "L17-COM",
                        "AN1-COM",
                        "Travaux des commissions",
                        enfants=_acte(
                            "L17-COM-FOND",
                            "AN1-COM-FOND",
                            "Travaux de la commission saisie au fond",
                            enfants=[
                                # Volontairement dans le désordre : la réunion
                                # (plus tardive) avant le renvoi.
                                _acte(
                                    "L17-REUNION",
                                    "AN1-COM-FOND-REUNION",
                                    "Réunion de commission",
                                    "2025-12-03T09:30:00.000+01:00",
                                    organeRef="PO59047",
                                ),
                                _acte(
                                    "L17-SAISIE",
                                    "AN1-COM-FOND-SAISIE",
                                    "Renvoi en commission au fond",
                                    "2025-11-04T00:00:00.000+01:00",
                                    organeRef="PO59047",
                                ),
                            ],
                        ),
                    ),
                    _acte(
                        "L17-DEC",
                        "AN1-DEBATS-DEC",
                        "Décision",
                        "2025-12-11T00:00:00.000+01:00",
                        statutConclusion={"fam_code": "TSORTF01", "libelle": "adoptée"},
                        voteRefs={"voteRef": ["VTANR5L17V9999", "VTANR5L17V1234"]},
                    ),
                ],
            )
        },
    }

    def test_aplatit_l_arbre_en_etapes_datees_triees(self):
        etapes = etapes_depuis_dossier(self.DOSSIER, {"PO59047": "Commission des finances"})

        self.assertEqual(
            [e["identifiant_source"] for e in etapes],
            ["L17-DEPOT", "L17-SAISIE", "L17-REUNION", "L17-DEC"],
        )
        self.assertEqual([e["ordre"] for e in etapes], [0, 1, 2, 3])
        reunion = etapes[2]
        self.assertEqual(reunion["phase"], "1ère lecture (1ère assemblée saisie)")
        self.assertEqual(reunion["chambre"], "AN")
        self.assertEqual(reunion["organe"], "Commission des finances")
        self.assertEqual(reunion["date"], date(2025, 12, 3))
        decision = etapes[3]
        self.assertEqual(decision["conclusion"], "adoptée")
        self.assertEqual(decision["organe"], "")
        self.assertEqual(decision["scrutins"], ["VTANR5L17V1234", "VTANR5L17V9999"])

    def test_texte_de_chaque_etape(self):
        # Formes réelles (DLR5L17N53067) : texte déposé, texte de la commission
        # d'un rapport, texte adopté d'une décision (pas sa version provisoire).
        dossier = {
            **self.DOSSIER,
            "actesLegislatifs": {
                "acteLegislatif": _acte(
                    "Y-AN1",
                    "AN1",
                    "1ère lecture",
                    enfants=[
                        _acte("Y-DEPOT", "AN1-DEPOT", "Dépôt", self.JOUR_DEPOT, texteAssocie="PIONANR5L17B2037"),
                        _acte(
                            "Y-RAPPORT",
                            "AN1-COM-FOND-RAPPORT",
                            "Dépôt de rapport",
                            "2025-12-03T00:00:00.000+01:00",
                            texteAssocie="RAPPANR5L17B2193",
                            texteAdopte="PIONANR5L17BTC2193",
                        ),
                        _acte(
                            "Y-DEC",
                            "AN1-DEBATS-DEC",
                            "Décision",
                            "2026-04-08T00:00:00.000+02:00",
                            textesAssocies={"texteAssocie": [
                                {"typeTexte": "TAP", "refTexteAssocie": "PIONANR5L17TAP0266"},
                                {"typeTexte": "BTA", "refTexteAssocie": "PIONANR5L17BTA0266"},
                            ]},
                        ),
                        _acte("Y-SEANCE", "AN1-DEBATS-SEANCE", "Séance", "2026-04-08T00:00:00.000+02:00"),
                    ],
                )
            },
        }

        textes = {e["identifiant_source"]: e["texte"] for e in etapes_depuis_dossier(dossier, {})}

        self.assertEqual(
            textes,
            {
                "Y-DEPOT": "PIONANR5L17B2037",
                "Y-RAPPORT": "PIONANR5L17BTC2193",
                "Y-DEC": "PIONANR5L17BTA0266",
                "Y-SEANCE": "",
            },
        )

    def test_organe_inconnu_du_referentiel_laisse_le_nom_vide(self):
        etapes = etapes_depuis_dossier(self.DOSSIER, {})

        self.assertEqual(etapes[2]["organe"], "")

    def test_proposition_de_loi_examinee_en_commission(self):
        self.assertTrue(est_loi_examinee(self.DOSSIER, etapes_depuis_dossier(self.DOSSIER, {})))

    JOUR_DEPOT = "2025-11-04T00:00:00.000+01:00"

    def test_simple_depot_n_est_pas_examine(self):
        dossier = {
            **self.DOSSIER,
            "actesLegislatifs": {
                "acteLegislatif": _acte(
                    "X-AN1",
                    "AN1",
                    "1ère lecture",
                    enfants=[
                        _acte("X-DEPOT", "AN1-DEPOT", "Dépôt", self.JOUR_DEPOT),
                        _acte("X-ETI", "AN1-ETI", "Etude d'impact", self.JOUR_DEPOT),
                        _acte("X-SAISIE", "AN1-COM-FOND-SAISIE", "Renvoi", self.JOUR_DEPOT),
                    ],
                )
            },
        }

        self.assertFalse(est_loi_examinee(dossier, etapes_depuis_dossier(dossier, {})))

    def test_resolution_n_est_pas_une_loi(self):
        dossier = {
            **self.DOSSIER,
            "procedureParlementaire": {"code": "8", "libelle": "Résolution"},
        }

        self.assertFalse(est_loi_examinee(dossier, etapes_depuis_dossier(dossier, {})))

    def test_dossier_fusionne_n_est_pas_retenu(self):
        dossier = {
            **self.DOSSIER,
            "fusionDossier": {"cause": "Examen commun", "dossierAbsorbantRef": "DLR5L17N1"},
        }

        self.assertFalse(est_loi_examinee(dossier, etapes_depuis_dossier(dossier, {})))


class StatutDepuisEtapesTests(SimpleTestCase):
    AUJOURD_HUI = date(2026, 1, 31)

    def statut(self, *etapes):
        return statut_depuis_etapes(list(etapes), self.AUJOURD_HUI)

    def test_sans_etape(self):
        self.assertEqual(self.statut(), ("", ""))

    def test_en_commission(self):
        self.assertEqual(
            self.statut(
                _etape("AN1-DEPOT", 1),
                _etape("AN1-COM-FOND-SAISIE", 1),
                _etape("AN1-COM-FOND-NOMIN", 5),
            ),
            (Loi.STATUT_EN_COMMISSION, "AN"),
        )

    def test_reunion_a_venir_ignoree(self):
        # Réunion inscrite à l'agenda le 10 février : pas encore tenue.
        reunion_future = {**_etape("AN1-COM-FOND-REUNION", 1), "date": date(2026, 2, 10)}

        self.assertEqual(
            self.statut(_etape("AN1-DEPOT", 1), _etape("AN1-COM-FOND-SAISIE", 1), reunion_future),
            (Loi.STATUT_DEPOSEE, "AN"),
        )

    def test_discussion_entamee_sans_decision(self):
        self.assertEqual(
            self.statut(_etape("AN1-COM-FOND-RAPPORT", 5), _etape("AN1-DEBATS-SEANCE", 9)),
            (Loi.STATUT_EN_SEANCE, "AN"),
        )

    def test_adoptee_en_premiere_lecture_attendue_dans_l_autre_chambre(self):
        self.assertEqual(
            self.statut(_etape("AN1-DEBATS-SEANCE", 9), _etape("AN1-DEBATS-DEC", 9, "adoptée")),
            (Loi.STATUT_EN_NAVETTE, "SENAT"),
        )

    def test_arrivee_dans_la_seconde_chambre(self):
        self.assertEqual(
            self.statut(
                _etape("AN1-DEBATS-DEC", 9, "adoptée"),
                _etape("SN1-DEPOT", 10),
                _etape("SN1-COM-FOND-SAISIE", 10),
            ),
            (Loi.STATUT_EN_NAVETTE, "SENAT"),
        )

    def test_adoptee_conforme_par_la_seconde_chambre(self):
        self.assertEqual(
            self.statut(
                _etape("AN1-DEBATS-DEC", 9, "adoptée"),
                _etape("SN1-DEBATS-DEC", 20, "adoptée sans modification"),
            ),
            (Loi.STATUT_ADOPTEE, ""),
        )

    def test_texte_de_cmp_adopte_par_les_deux_chambres(self):
        self.assertEqual(
            self.statut(
                _etape("CMP-DEC", 15, "Accord"),
                _etape("CMP-DEBATS-AN-DEC", 20, "adopté"),
                _etape(
                    "CMP-DEBATS-SN-DEC",
                    21,
                    "adopté, dans les conditions prévues à l'article 45, alinéa 3, "
                    "de la Constitution",
                ),
            ),
            (Loi.STATUT_ADOPTEE, ""),
        )

    def test_texte_de_cmp_adopte_par_une_seule_chambre(self):
        self.assertEqual(
            self.statut(
                _etape("CMP-DEC", 15, "Accord"), _etape("CMP-DEBATS-AN-DEC", 20, "adopté")
            ),
            (Loi.STATUT_EN_NAVETTE, "SENAT"),
        )

    def test_en_cmp(self):
        self.assertEqual(
            self.statut(_etape("SN1-DEBATS-DEC", 9, "modifiée"), _etape("CMP-SAISIE", 12)),
            (Loi.STATUT_EN_CMP, ""),
        )

    def test_lecture_definitive_par_49_3(self):
        self.assertEqual(
            self.statut(
                _etape(
                    "ANLDEF-DEBATS-DEC",
                    20,
                    "considéré comme adopté par l'Assemblée nationale en application de "
                    "l'article 49, alinéa 3 de la Constitution",
                )
            ),
            (Loi.STATUT_ADOPTEE, ""),
        )

    def test_motion_de_censure_releve_de_la_seance(self):
        self.assertEqual(
            self.statut(_etape("ANNLEC-DEBATS-SEANCE", 20), _etape("ANNLEC-MOTION-VOTE", 22)),
            (Loi.STATUT_EN_SEANCE, "AN"),
        )

    def test_rejetee(self):
        self.assertEqual(
            self.statut(_etape("AN1-DEBATS-DEC", 9, "rejetée")), (Loi.STATUT_REJETEE, "AN")
        )

    def test_retiree(self):
        self.assertEqual(
            self.statut(_etape("AN1-COM-FOND-NOMIN", 5), _etape("AN1-RTRINI", 9)),
            (Loi.STATUT_RETIREE, "AN"),
        )

    def test_conseil_constitutionnel(self):
        self.assertEqual(
            self.statut(_etape("CMP-DEBATS-SN-DEC", 20, "adopté"), _etape("CC-SAISIE-AN", 22)),
            (Loi.STATUT_ADOPTEE, ""),
        )
        self.assertEqual(
            self.statut(_etape("CC-SAISIE-AN", 22), _etape("CC-CONCLUSION", 28, "Non conforme")),
            (Loi.STATUT_CENSUREE, ""),
        )

    def test_promulguee_malgre_un_rapport_d_application_posterieur(self):
        self.assertEqual(
            self.statut(_etape("PROM-PUB", 25), _etape("AN-APPLI-RAPPORT", 30)),
            (Loi.STATUT_PROMULGUEE, ""),
        )


class StatutNonAboutiTests(SimpleTestCase):
    AUJOURD_HUI = date(2026, 9, 22)
    DEBUT_LEGISLATURE = date(2024, 7, 1)

    def test_texte_arrete_avec_une_legislature_precedente(self):
        etapes = [{**_etape("AN1-COM-FOND-NOMIN", 5), "date": date(2016, 3, 1)}]

        self.assertEqual(
            statut_depuis_etapes(etapes, self.AUJOURD_HUI, self.DEBUT_LEGISLATURE),
            (Loi.STATUT_NON_ABOUTI, ""),
        )

    def test_texte_ancien_repris_depuis_garde_son_statut(self):
        etapes = [
            {**_etape("AN1-DEBATS-DEC", 5, "adoptée"), "date": date(2023, 6, 1)},
            {**_etape("SN1-COM-FOND-NOMIN", 5), "date": date(2025, 2, 1)},
        ]

        self.assertEqual(
            statut_depuis_etapes(etapes, self.AUJOURD_HUI, self.DEBUT_LEGISLATURE),
            (Loi.STATUT_EN_COMMISSION, "SENAT"),
        )

    def test_texte_ancien_promulgue_reste_promulgue(self):
        etapes = [{**_etape("PROM-PUB", 5), "date": date(2016, 3, 1)}]

        self.assertEqual(
            statut_depuis_etapes(etapes, self.AUJOURD_HUI, self.DEBUT_LEGISLATURE),
            (Loi.STATUT_PROMULGUEE, ""),
        )


class LibelleStatutTests(SimpleTestCase):
    def test_libelles(self):
        cas = [
            (Loi.STATUT_EN_NAVETTE, "SENAT", "Transmise au Sénat"),
            (Loi.STATUT_EN_COMMISSION, "AN", "En commission à l'Assemblée"),
            (Loi.STATUT_REJETEE, "SENAT", "Rejetée par le Sénat"),
            (Loi.STATUT_PROMULGUEE, "", "Promulguée"),
        ]
        for statut, chambre, attendu in cas:
            with self.subTest(statut=statut):
                self.assertEqual(Loi(statut=statut, statut_chambre=chambre).libelle_statut, attendu)

    def test_famille_pour_la_pastille(self):
        cas = [
            (Loi.STATUT_PROMULGUEE, None, "adoptee"),
            (Loi.STATUT_CENSUREE, None, "rejetee"),
            (Loi.STATUT_EN_CMP, None, "en_cours"),
            (Loi.STATUT_NON_ABOUTI, None, "arretee"),
            # Sans statut : le dernier vote sur l'ensemble annoté par la liste.
            ("", "REJETE", "rejetee"),
            ("", "", "en_cours"),
        ]
        for statut, resultat, attendu in cas:
            with self.subTest(statut=statut, resultat=resultat):
                loi = Loi(statut=statut)
                if resultat is not None:
                    loi.resultat_dernier_ensemble = resultat
                self.assertEqual(loi.famille_statut, attendu)


class ChambresLoiTests(SimpleTestCase):
    def test_loi_an_avec_dossier_au_senat(self):
        loi = Loi(chambre="AN", identifiant_senat="pjl25-635")
        self.assertEqual(loi.chambres, ["AN", "SENAT"])
        self.assertEqual(loi.url_senat, "https://www.senat.fr/dossier-legislatif/pjl25-635.html")

    def test_loi_d_une_seule_chambre(self):
        for chambre in ("AN", "SENAT", "UE"):
            with self.subTest(chambre=chambre):
                loi = Loi(chambre=chambre)
                self.assertEqual(loi.chambres, [chambre])
                self.assertEqual(loi.url_senat, "")


class NomOrganePourEtapeTests(SimpleTestCase):
    def test_commission_permanente_garde_son_libelle(self):
        organe = {
            "uid": "PO419604",
            "codeType": "COMPER",
            "libelle": "Commission des affaires culturelles et de l'éducation",
        }

        self.assertEqual(
            nom_organe_pour_etape(organe), "Commission des affaires culturelles et de l'éducation"
        )

    def test_commission_speciale_reduite(self):
        # Organe réel (PO884839) : libellé de 330 caractères.
        organe = {
            "uid": "PO884839",
            "codeType": "CNPS",
            "libelle": "Commission spéciale chargée d'examiner la proposition de loi apportant "
            "une réponse intégrale au phénomène des violences sexuelles et sexistes contre "
            "les femmes et les enfants et la proposition de loi organique visant à adapter "
            "l'autorité judiciaire à la lutte contre les violences sexuelles et intrafamiliales",
            "libelleAbrege": "CS Réponse intégrale",
        }

        self.assertEqual(nom_organe_pour_etape(organe), "Commission spéciale")


# Item de vote réel (data.europarl.europa.eu, /meetings/MTG-PL-2026-07-09/
# vote-results), réduit aux champs utilisés : la procédure n'y est citée que
# pour certains textes (ici une position du Conseil en deuxième lecture).
_ITEM_VOTE_CONSEIL = {
    "activity_label": {
        "fr": "Dérogation temporaire à la directive vie privée et communications "
        "électroniques ***II",
        "en": "Temporary derogation from the ePrivacy directive ***II",
    },
    "structuredLabel": {
        "en": "<structuredLabel><title>Temporary derogation from the ePrivacy directive ***II"
        "</title><label>(11261/1/2026 – C10-0178/2026 – 2025/0429(COD)) (Majority of "
        "Parliament’s component Members required)</label></structuredLabel>",
    },
}
_ITEM_VOTE_RESOLUTIONS = {
    "activity_label": {"fr": "Prisonniers politiques à Cuba"},
    "structuredLabel": {
        "fr": "<structuredLabel><title>Prisonniers politiques à Cuba</title><label>"
        "RC-B10-0394/2026, B10-0394/2026, B10-0396/2026</label></structuredLabel>",
    },
}


class ContexteItemVotePeTests(SimpleTestCase):
    def test_titre_documents_et_procedure(self):
        contexte = pe.contexte_item_vote(_ITEM_VOTE_CONSEIL)

        self.assertEqual(
            contexte,
            {
                "titre": "Dérogation temporaire à la directive vie privée et communications "
                "électroniques",
                "documents": ["C10-0178/2026"],
                "procedure": "2025/0429(COD)",
            },
        )

    def test_plusieurs_documents_sans_procedure(self):
        contexte = pe.contexte_item_vote(_ITEM_VOTE_RESOLUTIONS)

        self.assertEqual(
            contexte["documents"], ["RC-B10-0394/2026", "B10-0394/2026", "B10-0396/2026"]
        )
        self.assertIsNone(contexte["procedure"])

    def test_identifiant_document(self):
        self.assertEqual(pe.identifiant_document("A10-0272/2025"), "A-10-2025-0272")
        self.assertEqual(pe.identifiant_document("RC-B10-0394/2026"), "RC-10-2026-0394")
        self.assertEqual(pe.identifiant_document("A9-0147/2022"), "A-9-2022-0147")
        # Documents du Conseil absents de l'API : procédure lue dans l'item.
        self.assertIsNone(pe.identifiant_document("C10-0178/2026"))


class PartieVoteePeTests(SimpleTestCase):
    """Titres bruts réels de décisions de vote de la 10e mandature."""

    def test_amendement_avec_emplacement(self):
        self.assertEqual(
            partie_votee_pe("A10-0272/2025 - Tomislav Sokol - Après le considérant 22 - Am 247"),
            ("AMENDEMENT", "amendement 247 (après le considérant 22)", "A10-0272/2025"),
        )

    def test_vote_par_division(self):
        self.assertEqual(
            partie_votee_pe("B10-0408/2025 - § 13/1"),
            ("AMENDEMENT", "paragraphe 13, 1re partie", "B10-0408/2025"),
        )

    def test_amendements_identiques(self):
        self.assertEqual(
            partie_votee_pe("B10-0406/2026 - Après le considérant C - Am 14= 59=")[1],
            "amendements identiques 14, 59 (après le considérant C)",
        )
        self.assertEqual(
            partie_votee_pe("C10-0178/2026 - Article 3, § 1, point a - Am 26 PC2 = 31 PC2 =")[1],
            "amendements identiques 26 PC2, 31 PC2 (article 3, paragraphe 1, point a)",
        )

    def test_divisions(self):
        self.assertEqual(
            partie_votee_pe("A10-0100/2026 - X Y - Am 10/2")[1], "amendement 10, 2e partie"
        )
        self.assertEqual(
            partie_votee_pe("A10-0100/2026 - X Y - Considérant B/1")[1],
            "considérant B, 1re partie",
        )

    def test_vote_final(self):
        for libelle in (
            "RC-B10-0357/2026 - Proposition de résolution (ensemble du texte)",
            "A10-0228/2025 - Paolo Borchia - Projet de décision du Conseil",
            "Proposition de décision du Conseil",
        ):
            with self.subTest(libelle=libelle):
                self.assertEqual(partie_votee_pe(libelle)[:2], ("VOTE_FINAL", "vote final"))

    def test_accord_provisoire_depose_comme_amendement(self):
        for libelle in (
            "A10-0131/2026 - Matteo Ricci - Accord provisoire - Am 18",
            "C10-0263/2025 - Accord provisoire - Am 137",
        ):
            with self.subTest(libelle=libelle):
                self.assertEqual(
                    partie_votee_pe(libelle)[:2],
                    ("VOTE_FINAL", "vote final sur l'accord provisoire"),
                )

    def test_vote_de_procedure(self):
        for libelle in (
            "Ordre du jour de mardi - Demande du groupe Renew - Moyen-Orient",
            "11-12 novembre",
        ):
            with self.subTest(libelle=libelle):
                self.assertEqual(partie_votee_pe(libelle), ("PROCEDURE", libelle, None))

    def test_procedure_sur_un_texte_sans_le_rapporteur(self):
        self.assertEqual(
            partie_votee_pe("A10-0098/2026 - Danuše Nerudová - Demande de renvoi en commission"),
            ("AUTRE", "demande de renvoi en commission", "A10-0098/2026"),
        )

    def test_amendement_budgetaire_sans_document(self):
        self.assertEqual(
            partie_votee_pe(
                "Projet de budget général de l'Union européenne pour l'exercice 2026 - "
                "toutes sections - 08 02 02 02 - Am 484"
            ),
            ("AMENDEMENT", "amendement 484 (toutes sections, 08 02 02 02)", None),
        )


class TitreScrutinPeTests(SimpleTestCase):
    def test_texte_et_partie(self):
        contexte = {"titre": "Médicaments critiques", "documents": ["A10-0272/2025"]}

        self.assertEqual(
            titre_scrutin_pe(
                "A10-0272/2025 - Tomislav Sokol - Après le considérant 22 - Am 247", contexte
            ),
            "Médicaments critiques — amendement 247 (après le considérant 22)",
        )

    def test_vote_final_reconnu_comme_vote_sur_l_ensemble(self):
        contexte = {"titre": "Prisonniers politiques à Cuba", "documents": ["RC-B10-0394/2026"]}

        titre = titre_scrutin_pe("RC-B10-0394/2026 - Proposition de résolution", contexte)

        self.assertEqual(titre, "Prisonniers politiques à Cuba — vote final")

    def test_accord_provisoire_reconnu_comme_vote_sur_l_ensemble(self):
        contexte = {"titre": "Poids lourds", "documents": ["A10-0131/2026"]}

        titre = titre_scrutin_pe("A10-0131/2026 - Matteo Ricci - Accord provisoire - Am 18", contexte)

        self.assertEqual(titre, "Poids lourds — vote final sur l'accord provisoire")
        self.assertIn(SUFFIXE_VOTE_FINAL_UE, titre)

    def test_precise_la_proposition_quand_plusieurs_sont_votees(self):
        contexte = pe.contexte_item_vote(_ITEM_VOTE_RESOLUTIONS)

        self.assertEqual(
            titre_scrutin_pe("B10-0396/2026 - Proposition de résolution", contexte),
            "Prisonniers politiques à Cuba — vote final (proposition B10-0396/2026)",
        )

    def test_procedure_ou_sans_intitule_inchange(self):
        libelle = "Ordre du jour de mardi - Demande du groupe Renew - Moyen-Orient"
        self.assertEqual(titre_scrutin_pe(libelle, {"titre": "Ordre du jour"}), libelle)
        self.assertEqual(
            titre_scrutin_pe("B10-0408/2025 - § 13/1", None), "B10-0408/2025 - § 13/1"
        )

    def test_jamais_plus_de_500_caracteres(self):
        contexte = {"titre": "x" * 600, "documents": []}

        titre = titre_scrutin_pe("A10-0272/2025 - Tomislav Sokol - § 1", contexte)

        self.assertLessEqual(len(titre), 500)
        self.assertTrue(titre.endswith(" — paragraphe 1"))


def _ligne_document_oeil(libelle, date_texte, id_synthese=None):
    """Ligne du tableau des documents d'une fiche de procédure OEIL (structure réelle)."""
    synthese = (
        f'<a href="/oeil/fr/document-summary?id={id_synthese}" target="_blank">'
        '<button class="btn btn-success btn-sm" type="button">Résumé</button></a>'
        if id_synthese
        else ""
    )
    return (
        f'<tr><th class="align-middle" scope="row"><span class="font-weight-normal">{libelle}'
        '</span></th><td class="align-middle"></td><td class="align-middle w-25">'
        f'<span>T10-0001/2026</span></td><td class="align-middle" >{date_texte}</td>'
        f'<td class="align-middle">{synthese}</td></tr>'
    )


class SyntheseOeilTests(SimpleTestCase):
    def test_garde_la_synthese_du_dernier_texte_adopte(self):
        fiche = "<table>" + "".join([
            _ligne_document_oeil("Rapport déposé de la commission, 1ère lecture", "07/05/2026", 1901135),
            _ligne_document_oeil("Texte adopté du Parlement, 1ère lecture/lecture unique", "20/01/2026", 11),
            _ligne_document_oeil("Texte adopté du Parlement, 2ème lecture", "07/10/2026", 12),
        ]) + "</table>"

        self.assertEqual(oeil.id_synthese_texte_adopte(fiche), 12)

    def test_none_tant_que_la_synthese_n_est_pas_publiee(self):
        fiche = "<table>" + "".join([
            _ligne_document_oeil("Rapport déposé de la commission, 1ère lecture", "07/05/2026", 1901135),
            _ligne_document_oeil("Texte adopté du Parlement, 1ère lecture/lecture unique", "07/10/2026"),
        ]) + "</table>"

        self.assertIsNone(oeil.id_synthese_texte_adopte(fiche))

    def test_texte_brut_un_paragraphe_par_bloc(self):
        page = """
        <h1>Hors du bloc</h1>
        <div class="es_product-content mb-3"><div>
        <p class="MsoNormal"><span lang="FR">Le Parlement européen a adopté par
        319 voix pour, 142 contre et 19 abstentions, une résolution.</span></p>
        <p><b>Prévention</b></p>
        <ul><li><p>premier point&nbsp;;</p></li><li>second point.</li></ul>
        <p>&nbsp;</p>
        </div></div>
        """

        self.assertEqual(
            oeil.texte_synthese(page),
            "Le Parlement européen a adopté par 319 voix pour, 142 contre et 19 abstentions, "
            "une résolution.\n\nPrévention\n\npremier point ;\n\nsecond point.",
        )

    def test_vide_sans_le_bloc_attendu(self):
        self.assertEqual(oeil.texte_synthese("<html><body>Page indisponible</body></html>"), "")


class LoiDepuisProcedurePeTests(SimpleTestCase):
    def test_une_loi_par_procedure(self):
        identifiant, defaults = loi_depuis_procedure_pe(
            "2025/0429(COD)", "Dérogation temporaire à la directive vie privée"
        )

        self.assertEqual(identifiant, "2025/0429(COD)")
        self.assertEqual(defaults["chambre"], "UE")
        self.assertEqual(defaults["titre"], "Dérogation temporaire à la directive vie privée")
        self.assertTrue(defaults["url_source"].endswith("reference=2025/0429(COD)"))

    def test_type_de_procedure(self):
        self.assertEqual(
            Loi(chambre="UE", identifiant_source="2025/0429(COD)").type_procedure,
            "Procédure législative",
        )
        self.assertEqual(
            Loi(chambre="UE", identifiant_source="2026/2874(RSP)").type_procedure, "Résolution"
        )
        self.assertEqual(
            Loi(chambre="UE", identifiant_source="2026/9999(XYZ)").type_procedure,
            "Procédure européenne",
        )
        self.assertEqual(Loi(chambre="AN", identifiant_source="DLR5L17N1").type_procedure, "")

    def test_type_de_sous_procedure_et_organisation_du_parlement(self):
        # Le suffixe de sous-procédure prime sur le type de la procédure
        # principale entre parenthèses.
        self.assertEqual(
            Loi(chambre="UE", identifiant_source="2025/0571R(APP)").type_procedure,
            "Rapport intérimaire",
        )
        self.assertEqual(
            Loi(chambre="UE", identifiant_source="2024/0260M(NLE)").type_procedure, "Résolution"
        )
        self.assertEqual(
            Loi(chambre="UE", identifiant_source="2024/2115(RSO)").type_procedure,
            "Organisation du Parlement",
        )


class ReferenceProcedurePeTests(SimpleTestCase):
    """Sous-procédures (suffixe R ou M) : 196 scrutins restaient sans Loi."""

    def test_reconnait_les_sous_procedures(self):
        for reference in ("2025/0571R(APP)", "2024/0260M(NLE)", "2025/0429(COD)"):
            self.assertTrue(pe.RE_PROCEDURE.fullmatch(reference), reference)

    def test_rejette_un_suffixe_inconnu(self):
        self.assertIsNone(pe.RE_PROCEDURE.fullmatch("2025/0571X(APP)"))

    def test_procedure_citee_dans_le_structured_label(self):
        item = {
            "activity_label": {"fr": "Cadre financier pluriannuel"},
            "structuredLabel": {"fr": "A10-0105/2026 - 2025/0571R(APP)"},
        }

        contexte = pe.contexte_item_vote(item)

        self.assertEqual(contexte["procedure"], "2025/0571R(APP)")


class ExerciceAmendementBudgetPeTests(SimpleTestCase):
    def test_exercice_d_un_amendement_au_budget(self):
        self.assertEqual(
            exercice_amendement_budget_pe(
                "Projet de budget général de l'Union européenne pour l'exercice 2026 - "
                "toutes sections - 08 04 01 - Am 363"
            ),
            2026,
        )

    def test_autre_libelle(self):
        self.assertIsNone(exercice_amendement_budget_pe("A10-0192/2025 - § 37 - Am 89"))
        self.assertIsNone(exercice_amendement_budget_pe(""))
        self.assertIsNone(exercice_amendement_budget_pe(None))

    def test_titre_dans_loi(self):
        loi = Loi(chambre="UE", identifiant_source="2025/0102(COD)", titre="Médicaments critiques")
        scrutin = Scrutin(chambre="UE", loi=loi, titre="Médicaments critiques — amendement 247")

        self.assertEqual(scrutin.titre_dans_loi, "Amendement 247")
        self.assertEqual(
            Scrutin(chambre="AN", titre="l'ensemble du projet de loi").titre_dans_loi,
            "l'ensemble du projet de loi",
        )


class NumeroAmendementDepuisTitreTests(SimpleTestCase):
    def test_amendement(self):
        self.assertEqual(
            numero_amendement_depuis_titre(
                "l'amendement n° 1217 de M. Dutremble à l'article 3 du projet de loi"
            ),
            "1217",
        )
        self.assertEqual(numero_amendement_depuis_titre("l’amendement n°42 de Mme X"), "42")
        self.assertEqual(
            numero_amendement_depuis_titre("l'amendement de suppression n° 9 de Mme Y"), "9"
        )
        self.assertEqual(numero_amendement_depuis_titre("l' amendement n°  6 de M. Guedj"), "6")
        self.assertEqual(numero_amendement_depuis_titre("l'amendement 70 de M. Brun"), "70")

    def test_sous_amendement_retient_son_numero_pas_celui_du_parent(self):
        self.assertEqual(
            numero_amendement_depuis_titre(
                "le sous-amendement n° 35 de Mme Belluco à l'amendement n° 10 de Mme Nosbé "
                "à l'article unique de la proposition de loi"
            ),
            "35",
        )
        self.assertEqual(
            numero_amendement_depuis_titre("le sous amendement 80 de l'amendement 71"), "80"
        )
        self.assertEqual(
            numero_amendement_depuis_titre("le sous-amendmeent n° 196 de M. Léaument"), "196"
        )

    def test_amendements_identiques(self):
        self.assertEqual(
            numero_amendement_depuis_titre(
                "les amendements identiques n° 7 de M. Larrivé et n° 10 de M. Laurent"
            ),
            "7",
        )

    def test_pas_d_amendement_precis(self):
        self.assertIsNone(
            numero_amendement_depuis_titre(
                "les amendements de suppression de l'article 2 du projet de loi constitutionnelle"
            )
        )
        self.assertIsNone(numero_amendement_depuis_titre("l'ensemble du projet de loi"))
        self.assertIsNone(
            numero_amendement_depuis_titre(
                "l'article unique du projet de loi portant amendement de l'article 6 du Protocole"
            )
        )
        self.assertIsNone(
            numero_amendement_depuis_titre(
                "la demande de seconde délibération sur l'amendement n° 2 de M. Brun"
            )
        )


def _amendement(numero_long="35", organe="AN", seance="RUANR5L17S2027IDS30932", libelle=None, expose="<p>Justification</p>"):
    """Amendement minimal au format de l'archive AN (balises "nil" XML comprises)."""
    nil = {"@xsi:nil": "true"}
    return {
        "identification": {"numeroLong": numero_long, "prefixeOrganeExamen": organe},
        "seanceDiscussionRef": seance if seance else nil,
        "signataires": {"libelle": libelle or "Mme&#160;Belluco, M.&#160;Peytavie"},
        "corps": {"contenuAuteur": {"exposeSommaire": expose if expose else nil}},
    }


class NumeroCourtAmendementTests(SimpleTestCase):
    def test_formes_de_la_source(self):
        self.assertEqual(numero_court_amendement("921"), "921")
        self.assertEqual(numero_court_amendement("I-921"), "921")
        self.assertEqual(numero_court_amendement("II-487 (Rect)"), "487")
        self.assertEqual(numero_court_amendement("35 (2ème Rect)"), "35")

    def test_numero_de_commission_ou_absent(self):
        self.assertIsNone(numero_court_amendement("CL87"))
        self.assertIsNone(numero_court_amendement(None))


class FicheAmendementTests(SimpleTestCase):
    def test_amendement_de_seance(self):
        self.assertEqual(
            fiche_amendement("DLR5L17N54557", _amendement()),
            {
                "seance": "RUANR5L17S2027IDS30932",
                "dossier": "DLR5L17N54557",
                "numero": "35",
                "auteur": "Belluco",
                "expose": "Justification",
            },
        )

    def test_amendement_de_commission_ignore(self):
        self.assertIsNone(fiche_amendement("DLR5L17N54557", _amendement(organe="CION_LOIS")))

    def test_amendement_non_discute_et_sans_expose(self):
        fiche = fiche_amendement("DLR5L17N54557", _amendement(seance=None, expose=None))
        self.assertIsNone(fiche["seance"])
        self.assertEqual(fiche["expose"], "")

    def test_auteur_gouvernement(self):
        fiche = fiche_amendement("DLR5L17N54557", _amendement(libelle="le Gouvernement"))
        self.assertEqual(fiche["auteur"], "Gouvernement")


class ChoisirExposeTests(SimpleTestCase):
    TITRE = "l'amendement n° 6 de M. de Lépinau à l'article 2 de la proposition de loi"

    def _fiche(self, auteur, expose):
        return {"seance": "S", "dossier": "D", "numero": "6", "auteur": auteur, "expose": expose}

    def test_aucune_fiche(self):
        self.assertEqual(choisir_expose(self.TITRE, []), "")

    def test_fiches_concordantes(self):
        fiches = [self._fiche("de Lépinau", "A"), self._fiche("de Lépinau", "A")]
        self.assertEqual(choisir_expose(self.TITRE, fiches), "A")

    def test_ambiguite_levee_par_l_auteur_cite_dans_le_titre(self):
        fiches = [self._fiche("Dupont", "B"), self._fiche("de Lépinau", "A")]
        self.assertEqual(choisir_expose(self.TITRE, fiches), "A")

    def test_ambiguite_non_levee(self):
        fiches = [self._fiche("Dupont", "B"), self._fiche("Martin", "A")]
        self.assertEqual(choisir_expose(self.TITRE, fiches), "")

    def test_expose_vide_de_l_amendement_vote_n_est_pas_remplace(self):
        fiches = [self._fiche("de Lépinau", ""), self._fiche("Dupont", "B")]
        self.assertEqual(choisir_expose(self.TITRE, fiches), "")


class ChoisirDossierTests(SimpleTestCase):
    TITRE = "l'amendement n° 921 de M. Renault à l'article 36 du projet de loi de finances"

    def _fiche(self, auteur, dossier, expose):
        return {"seance": "S", "dossier": dossier, "numero": "921", "auteur": auteur, "expose": expose}

    def test_meme_dossier_malgre_des_exposes_differents(self):
        # "I-921" et "II-921" de la même loi de finances, auteurs non cités.
        fiches = [self._fiche("Dupont", "DLR1", "A"), self._fiche("Martin", "DLR1", "B")]
        self.assertEqual(choisir_dossier(self.TITRE, fiches), "DLR1")
        self.assertEqual(choisir_expose(self.TITRE, fiches), "")

    def test_dossiers_departages_par_l_auteur(self):
        fiches = [self._fiche("Dupont", "DLR1", "A"), self._fiche("Renault", "DLR2", "B")]
        self.assertEqual(choisir_dossier(self.TITRE, fiches), "DLR2")

    def test_dossiers_ambigus(self):
        fiches = [self._fiche("Dupont", "DLR1", "A"), self._fiche("Martin", "DLR2", "B")]
        self.assertIsNone(choisir_dossier(self.TITRE, fiches))
        self.assertIsNone(choisir_dossier(self.TITRE, []))


def _texte_dosleg(texcod, jour, origine, libelle, assemblee, lecture="1", libelle_lecture="Première lecture"):
    return {
        "texcod": texcod,
        "date": jour,
        "origine": origine,
        "libelle_origine": libelle,
        "assemblee_origine": assemblee,
        "assemblee": assemblee,
        "lecture": lecture,
        "libelle_lecture": libelle_lecture,
        "ordre_lecture": 1,
        "ordre_passage": 1,
        "organe": "commission des affaires étrangères",
    }


def _dossier_dosleg(textes, groupe="cvn", promulgation=None, date_cc=None, decision_cc=""):
    return {
        "loicod": "29357",
        "signet": "pjl07-464",
        "groupe": groupe,
        "date_promulgation": promulgation,
        "date_decision_cc": date_cc,
        "decision_cc": decision_cc,
        "textes": textes,
    }


# Parcours réel de pjl07-464 (accord avec le Bénin), d'après dosleg.
_TEXTES_PJL07_464 = [
    _texte_dosleg("76273", date(2008, 7, 15), "1", "déposé au Sénat", "S"),
    _texte_dosleg("77234", date(2008, 12, 16), "11", "adopté par le Sénat", "S"),
    _texte_dosleg("77122", date(2008, 12, 17), "3", "transmis à l'Assemblée nationale", "A"),
    _texte_dosleg(
        "78322", date(2009, 5, 14), "14", "adopté définitivement par l'Assemblée nationale", "A"
    ),
]


class EtapesDepuisDossierDoslegTests(SimpleTestCase):
    def test_traduit_le_parcours_en_codes_d_acte_de_l_an(self):
        etapes, ignorees = etapes_depuis_dossier_dosleg(
            _dossier_dosleg(_TEXTES_PJL07_464, promulgation=date(2009, 5, 26))
        )

        self.assertEqual(ignorees, [])
        self.assertEqual(
            [(etape["code_acte"], etape["chambre"], etape["date"]) for etape in etapes],
            [
                ("SN1-DEPOT", "SENAT", date(2008, 7, 15)),
                ("SN1-DEBATS-DEC", "SENAT", date(2008, 12, 16)),
                ("AN1-DEPOT", "AN", date(2008, 12, 17)),
                ("AN1-DEBATS-DEC", "AN", date(2009, 5, 14)),
                ("PROM-PUB", "", date(2009, 5, 26)),
            ],
        )
        self.assertEqual(etapes[1]["conclusion"], "adopté par le Sénat")
        self.assertEqual(etapes[0]["phase"], "1ère lecture")
        self.assertEqual(etapes[0]["identifiant_source"], "SNDL-T76273")
        self.assertEqual(etapes[4]["identifiant_source"], "SNDL-29357-PROM")
        self.assertEqual([etape["ordre"] for etape in etapes], [0, 1, 2, 3, 4])
        # Commission seulement sur une étape de commission.
        self.assertEqual(etapes[0]["organe"], "")

    def test_statut_promulguee(self):
        etapes, _ = etapes_depuis_dossier_dosleg(
            _dossier_dosleg(_TEXTES_PJL07_464, promulgation=date(2009, 5, 26))
        )

        self.assertEqual(
            statut_depuis_etapes(etapes, date(2026, 10, 13)), (Loi.STATUT_PROMULGUEE, "")
        )

    def test_adoption_definitive_sans_promulgation_vaut_adoptee(self):
        etapes, _ = etapes_depuis_dossier_dosleg(_dossier_dosleg(_TEXTES_PJL07_464))

        self.assertEqual(statut_depuis_etapes(etapes, date(2009, 5, 20)), (Loi.STATUT_ADOPTEE, ""))

    def test_rejet_par_le_senat(self):
        # Cas réel : ppl10-300, rejetée en séance le 04/05/2011.
        etapes, _ = etapes_depuis_dossier_dosleg(
            _dossier_dosleg(
                [
                    _texte_dosleg("1", date(2011, 2, 10), "1", "déposé au Sénat", "S"),
                    _texte_dosleg("2", date(2011, 5, 4), "8", "rejeté par le Sénat", "S"),
                ],
                groupe="ppl",
            )
        )

        self.assertEqual(
            statut_depuis_etapes(etapes, date(2011, 6, 1)), (Loi.STATUT_REJETEE, "SENAT")
        )

    def test_rejet_considere_comme_tel(self):
        etapes, _ = etapes_depuis_dossier_dosleg(
            _dossier_dosleg(
                [_texte_dosleg("1", date(2020, 3, 2), "42", "considéré comme rejeté par le Sénat", "S")],
                groupe="pjl",
            )
        )

        self.assertEqual(
            statut_depuis_etapes(etapes, date(2020, 4, 1), debut_legislature=date(2017, 6, 21)),
            (Loi.STATUT_REJETEE, "SENAT"),
        )

    def test_censure_du_conseil_constitutionnel(self):
        etapes, _ = etapes_depuis_dossier_dosleg(
            _dossier_dosleg(_TEXTES_PJL07_464, date_cc=date(2009, 5, 20), decision_cc="non conforme")
        )

        self.assertEqual(etapes[-1]["code_acte"], "CC-CONCLUSION")
        self.assertEqual(etapes[-1]["conclusion"], "Non conforme")
        self.assertEqual(statut_depuis_etapes(etapes, date(2009, 6, 1)), (Loi.STATUT_CENSUREE, ""))

    def test_commission_mixte_paritaire(self):
        etapes, _ = etapes_depuis_dossier_dosleg(
            _dossier_dosleg(
                [
                    _texte_dosleg("1", date(2021, 2, 11), "29", "de la commission", "I", "4", "CMP"),
                    _texte_dosleg("2", date(2021, 2, 16), "5", "adopté par l'Assemblée nationale", "A", "4", "CMP"),
                    _texte_dosleg("3", date(2021, 2, 16), "9", "adopté définitivement par le Sénat", "S", "4", "CMP"),
                ]
            )
        )

        self.assertEqual(
            [(etape["code_acte"], etape["conclusion"]) for etape in etapes],
            [
                ("CMP-DEC", "Accord"),
                ("CMP-DEBATS-AN-DEC", "adopté par l'Assemblée nationale"),
                ("CMP-DEBATS-SN-DEC", "adopté définitivement par le Sénat"),
            ],
        )
        self.assertEqual(statut_depuis_etapes(etapes, date(2021, 2, 20)), (Loi.STATUT_ADOPTEE, ""))

    def test_origine_inconnue_ignoree_et_signalee(self):
        etapes, ignorees = etapes_depuis_dossier_dosleg(
            _dossier_dosleg([_texte_dosleg("1", date(2011, 2, 10), "35", "transmis à la commission", "S")])
        )

        self.assertEqual(etapes, [])
        self.assertEqual(ignorees, ["35"])


class ImporterEtapesLoisDepuisSenatTests(TestCase):
    """Import du parcours dosleg, sur une vraie base."""

    def setUp(self):
        self.loi_senat = Loi.objects.create(
            titre="Accord avec le Bénin", chambre="SENAT", identifiant_source="pjl07-464"
        )
        self.loi_an = Loi.objects.create(
            titre="Texte AN", chambre="AN", identifiant_source="DLR5L15N1", statut=Loi.STATUT_EN_COMMISSION
        )

    def _importer(self, dossiers):
        with mock.patch("apps.scrutins.tasks.senat.sn.iter_dossiers_dosleg", return_value=dossiers):
            return importer_etapes_lois_depuis_senat()

    def test_cree_les_etapes_et_le_statut(self):
        resultat = self._importer(
            [_dossier_dosleg(_TEXTES_PJL07_464, promulgation=date(2009, 5, 26))]
        )

        self.assertEqual(resultat["lois"], 1)
        self.assertEqual(self.loi_senat.etapes.count(), 5)
        self.loi_senat.refresh_from_db()
        self.assertEqual(self.loi_senat.statut, Loi.STATUT_PROMULGUEE)
        self.loi_an.refresh_from_db()
        self.assertEqual(self.loi_an.statut, Loi.STATUT_EN_COMMISSION)

    def test_supprime_une_etape_disparue_et_reste_idempotent(self):
        self._importer([_dossier_dosleg(_TEXTES_PJL07_464, promulgation=date(2009, 5, 26))])

        resultat = self._importer([_dossier_dosleg(_TEXTES_PJL07_464)])

        self.assertEqual(resultat["etapes_supprimees"], 1)
        self.assertFalse(self.loi_senat.etapes.filter(code_acte="PROM-PUB").exists())
        self.assertEqual(self.loi_senat.etapes.count(), 4)

    def test_resolution_sans_statut(self):
        self._importer(
            [
                _dossier_dosleg(
                    [
                        _texte_dosleg("1", date(2016, 2, 23), "1", "déposé au Sénat", "S"),
                        _texte_dosleg("2", date(2016, 4, 6), "34", "devenu résolution du Sénat", "S"),
                    ],
                    groupe="ppr",
                )
            ]
        )

        self.loi_senat.refresh_from_db()
        self.assertEqual(self.loi_senat.statut, "")
        self.assertEqual(EtapeLoi.objects.filter(loi=self.loi_senat).count(), 2)


def _etape_simple(code, jour, chambre, conclusion="", ordre=0):
    return {"code_acte": code, "date": jour, "chambre": chambre, "conclusion": conclusion, "ordre": ordre}


class ComplementsDoslegTests(SimpleTestCase):
    # Cas réel : pjl16-528, accord avec l'Autriche. Le dossier AN s'arrête au
    # retrait de 2017 (changement de législature) ; dosleg suit le texte
    # redéposé jusqu'à sa promulgation.
    ETAPES_AN = [
        _etape_simple("SN1-DEPOT", date(2017, 4, 27), "SENAT", ordre=0),
        _etape_simple("SN1-RTRINI", date(2017, 10, 23), "SENAT", ordre=1),
    ]
    ETAPES_DOSLEG = [
        _etape_simple("AN1-DEPOT", date(2017, 10, 24), "AN", ordre=0),
        _etape_simple("AN1-DEBATS-DEC", date(2018, 5, 24), "AN", "adopté par l'Assemblée nationale", 1),
        _etape_simple("SN1-COM-FOND-RAPPORT", date(2018, 7, 11), "SENAT", ordre=2),
        _etape_simple("SN1-DEBATS-DEC", date(2018, 7, 26), "SENAT", "adopté définitivement par le Sénat", 3),
        _etape_simple("PROM-PUB", date(2018, 8, 4), "", ordre=4),
    ]

    def test_ajoute_seulement_les_etapes_decisives_absentes(self):
        complements = complements_dosleg(self.ETAPES_AN, self.ETAPES_DOSLEG)

        self.assertEqual(
            [(etape["code_acte"], etape["ordre"]) for etape in complements],
            [
                ("AN1-DEBATS-DEC", ORDRE_COMPLEMENT_DOSLEG + 1),
                ("SN1-DEBATS-DEC", ORDRE_COMPLEMENT_DOSLEG + 3),
                ("PROM-PUB", ORDRE_COMPLEMENT_DOSLEG + 4),
            ],
        )
        self.assertEqual(
            statut_depuis_etapes(
                etapes_completees(self.ETAPES_AN, complements), date(2026, 10, 13)
            ),
            (Loi.STATUT_PROMULGUEE, ""),
        )

    def test_decision_deja_presente_a_quelques_jours_pres(self):
        etapes_an = [_etape_simple("SN1-DEBATS-DEC", date(2018, 7, 24), "SENAT", "adopté", 0)]

        complements = complements_dosleg(etapes_an, self.ETAPES_DOSLEG[3:4])

        self.assertEqual(complements, [])

    def test_meme_date_mais_autre_chambre_reste_un_complement(self):
        etapes_an = [_etape_simple("AN1-DEBATS-DEC", date(2018, 7, 26), "AN", "adopté", 0)]

        complements = complements_dosleg(etapes_an, self.ETAPES_DOSLEG[3:4])

        self.assertEqual([etape["code_acte"] for etape in complements], ["SN1-DEBATS-DEC"])

    def test_jamais_une_seconde_promulgation(self):
        # Date de la loi côté AN, date du Journal officiel côté dosleg.
        etapes_an = [_etape_simple("PROM-PUB", date(2018, 7, 20), "", ordre=0)]

        self.assertEqual(complements_dosleg(etapes_an, self.ETAPES_DOSLEG[4:]), [])

    def test_un_complement_suit_les_etapes_an_du_meme_jour(self):
        etapes_an = [_etape_simple("AN1-DEPOT", date(2018, 8, 4), "AN", ordre=7)]
        complements = complements_dosleg([], self.ETAPES_DOSLEG[4:])

        self.assertEqual(
            [etape["code_acte"] for etape in etapes_completees(etapes_an, complements)],
            ["AN1-DEPOT", "PROM-PUB"],
        )


class ComplementsDoslegImportTests(TestCase):
    """Compléments dosleg d'une loi AN, et leur survie à l'import AN."""

    def setUp(self):
        self.loi = Loi.objects.create(
            titre="Accord avec l'Autriche",
            chambre="AN",
            identifiant_source=EtapesDepuisDossierTests.DOSSIER["uid"],
            identifiant_senat="pjl07-464",
            statut=Loi.STATUT_RETIREE,
        )
        EtapeLoi.objects.create(
            loi=self.loi, identifiant_source="AN-1", code_acte="SN1-DEPOT", libelle="Dépôt",
            phase="1ère lecture", chambre="SENAT", date=date(2008, 7, 15), ordre=0,
        )

    def _importer_dosleg(self, dossier=None):
        dossier = dossier or _dossier_dosleg(_TEXTES_PJL07_464, promulgation=date(2009, 5, 26))
        with mock.patch("apps.scrutins.tasks.senat.sn.iter_dossiers_dosleg", return_value=[dossier]):
            return importer_etapes_lois_depuis_senat()

    def test_complete_la_loi_an_et_recalcule_son_statut(self):
        resultat = self._importer_dosleg()

        self.assertEqual(resultat["lois_an_completees"], 1)
        self.assertEqual(
            list(self.loi.etapes.values_list("code_acte", flat=True)),
            ["SN1-DEPOT", "SN1-DEBATS-DEC", "AN1-DEBATS-DEC", "PROM-PUB"],
        )
        self.loi.refresh_from_db()
        self.assertEqual(self.loi.statut, Loi.STATUT_PROMULGUEE)

    def test_l_import_an_garde_les_complements_et_leur_statut(self):
        # Promulgation postérieure aux étapes du dossier AN de test (2025).
        self._importer_dosleg(_dossier_dosleg([], promulgation=date(2026, 3, 2)))

        _importer_etapes([EtapesDepuisDossierTests.DOSSIER], {}, date(2026, 10, 13))

        self.assertTrue(self.loi.etapes.filter(code_acte="PROM-PUB").exists())
        self.assertFalse(self.loi.etapes.filter(identifiant_source="AN-1").exists())
        self.loi.refresh_from_db()
        self.assertEqual(self.loi.statut, Loi.STATUT_PROMULGUEE)
