from datetime import date, timedelta
from importlib import import_module
from unittest import mock

from django.test import SimpleTestCase
from django.utils import timezone

from .tasks import (
    DUREE_VALIDITE_PHOTO,
    _clore_mandats_absents,
    commission_depuis_organe,
    commission_depuis_senateur,
    collaborateurs_depuis_acteur,
    commissions_depuis_acteur,
    groupe_depuis_organe,
    groupes_depuis_acteur,
    elu_depuis_acteur,
    elu_depuis_acteur_legislature,
    elu_depuis_mep,
    elu_depuis_senateur,
    identifiant_source_depuis_wikidata,
    lieu_de_naissance,
    mandat_le_plus_recent_par_matricule,
    mandat_sans_dump,
    normaliser_departement,
    photo_a_copier,
)

# Échantillon réel de l'archive historique AMO30 (data.assemblee-nationale.fr),
# acteur PA793872 (Nathalie Oziol), réélue de la 16e à la 17e législature :
# porte deux mandats "ASSEMBLEE" distincts, un par législature. Récupéré lors
# de la conception de l'import de l'historique des législatures.
_ACTEUR_OZIOL = {
    "uid": "PA793872",
    "etatCivil": {"ident": {"civ": "Mme", "prenom": "Nathalie", "nom": "Oziol"}},
    "mandats": {
        "mandat": [
            {
                "acteurRef": "PA793872",
                "legislature": "16",
                "typeOrgane": "ASSEMBLEE",
                "dateDebut": "2022-06-19",
                "dateFin": "2024-06-09",
                "election": {
                    "lieu": {"departement": "Hérault", "numCirco": "2"},
                },
            },
            {
                "acteurRef": "PA793872",
                "legislature": "17",
                "typeOrgane": "ASSEMBLEE",
                "dateDebut": "2024-06-30",
                "dateFin": None,
                "election": {
                    "lieu": {"departement": "Hérault", "numCirco": "2"},
                },
            },
        ]
    },
}


class EluDepuisSenateurTests(SimpleTestCase):
    def test_construit_identifiant_et_defaults_depuis_une_fixture_reelle(self):
        # Échantillon réel de ODSEN_GENERAL.json / de la table elusen du dump
        # export_sens (data.senat.fr, matricule 83008P).
        general_row = {
            "Matricule": "83008P",
            "Qualite": "M.",
            "Nom_usuel": "Abadie",
            "Prenom_usuel": "François",
            "Etat": "ANCIEN",
            "Circonscription": "Hautes-Pyrénées",
        }
        mandat = {
            "matricule": "83008P",
            "date_debut": date(1992, 10, 2),
            "date_fin": date(2001, 3, 2),
        }

        identifiant_source, defaults = elu_depuis_senateur(
            general_row, mandat, mandat_en_cours=False
        )

        self.assertEqual(identifiant_source, "83008P")
        self.assertEqual(
            defaults,
            {
                "nom": "Abadie",
                "prenom": "François",
                "chambre": "SENAT",
                "circonscription": "Hautes-Pyrénées",
                "departement_nom": "Hautes-Pyrénées",
                "date_debut_mandat": date(1992, 10, 2),
                "date_fin_mandat": date(2001, 3, 2),
                "mandat_en_cours": False,
            },
        )

    def test_mandat_en_cours_sans_date_de_fin(self):
        general_row = {
            "Matricule": "21071F",
            "Nom_usuel": "Dupont",
            "Prenom_usuel": "Jean",
            "Circonscription": "Paris",
        }
        mandat = {"matricule": "21071F", "date_debut": date(2023, 10, 2), "date_fin": None}

        _, defaults = elu_depuis_senateur(general_row, mandat, mandat_en_cours=True)

        self.assertEqual(defaults["date_debut_mandat"], date(2023, 10, 2))
        self.assertIsNone(defaults["date_fin_mandat"])
        self.assertTrue(defaults["mandat_en_cours"])

    def test_sans_mandat_connu(self):
        # Sénateur actif (Etat == "ACTIF" côté ODSEN_GENERAL) sans aucun
        # mandat daté dans la source : ne doit pas empêcher l'import.
        general_row = {
            "Matricule": "21071F",
            "Nom_usuel": "Aeschlimann",
            "Prenom_usuel": "Marie-Do",
            "Circonscription": "Hauts-de-Seine",
        }

        identifiant_source, defaults = elu_depuis_senateur(
            general_row, None, mandat_en_cours=True
        )

        self.assertEqual(identifiant_source, "21071F")
        self.assertIsNone(defaults["date_debut_mandat"])
        self.assertIsNone(defaults["date_fin_mandat"])
        self.assertTrue(defaults["mandat_en_cours"])


class MandatLePlusRecentParMatriculeTests(SimpleTestCase):
    def test_ne_retient_que_le_mandat_le_plus_recent_par_senateur(self):
        # Même matricule que l'exemple réel ci-dessus (Abadie, 2 mandats :
        # 1983-1992 puis 1992-2001) : seul le second doit être retenu.
        mandats = [
            {"matricule": "83008P", "date_debut": date(1983, 10, 3), "date_fin": date(1992, 10, 1)},
            {"matricule": "83008P", "date_debut": date(1992, 10, 2), "date_fin": date(2001, 3, 2)},
        ]

        resultat = mandat_le_plus_recent_par_matricule(mandats)

        self.assertEqual(len(resultat), 1)
        self.assertEqual(resultat["83008P"]["date_debut"], date(1992, 10, 2))

    def test_ignore_les_mandats_sans_date_de_debut(self):
        resultat = mandat_le_plus_recent_par_matricule(
            [{"matricule": "83008P", "date_debut": None, "date_fin": None}]
        )

        self.assertEqual(resultat, {})


class EluDepuisActeurLegislatureTests(SimpleTestCase):
    def test_retient_le_mandat_de_la_legislature_demandee_pas_le_premier(self):
        # PA793872 a un mandat "16" ET un mandat "17" (voir _ACTEUR_OZIOL) :
        # vérifie que le bon mandat est choisi selon la législature demandée,
        # pas simplement le premier de la liste.
        identifiant_source, defaults = elu_depuis_acteur_legislature(_ACTEUR_OZIOL, "16")

        self.assertEqual(identifiant_source, "PA793872")
        self.assertEqual(defaults["date_debut_mandat"], "2022-06-19")
        self.assertEqual(defaults["date_fin_mandat"], "2024-06-09")
        self.assertEqual(defaults["departement_nom"], "Hérault")
        self.assertEqual(defaults["numero_circonscription"], 2)
        self.assertFalse(defaults["mandat_en_cours"])

        identifiant_source, defaults = elu_depuis_acteur_legislature(_ACTEUR_OZIOL, "17")

        self.assertEqual(identifiant_source, "PA793872")
        self.assertEqual(defaults["date_debut_mandat"], "2024-06-30")
        self.assertIsNone(defaults["date_fin_mandat"])
        self.assertEqual(defaults["departement_nom"], "Hérault")
        self.assertEqual(defaults["numero_circonscription"], 2)
        # mandat_en_cours reste False même pour la 17e (législature courante) :
        # cette fonction n'est en pratique jamais appelée pour elle (voir sa
        # docstring) — le test vérifie juste qu'elle ne plante pas, pas une
        # sémantique "actuel" qu'elle ne prétend pas porter ici.
        self.assertFalse(defaults["mandat_en_cours"])

    def test_none_si_aucun_mandat_pour_cette_legislature(self):
        self.assertIsNone(elu_depuis_acteur_legislature(_ACTEUR_OZIOL, "15"))


# Échantillon réel (simplifié) de data.europarl.europa.eu/api/v2/meps/22858
# (Fabienne Keller), récupéré lors de la conception du connecteur PE :
# hasMembership tronquée aux entrées pertinentes pour ces tests
# (MEMBER_PARLIAMENT ancien ET en cours, pour vérifier que le bon est choisi).
_MEP_KELLER = {
    "identifier": "22858",
    "familyName": "Keller",
    "givenName": "Fabienne",
    "hasMembership": [
        {
            "role": "def/ep-roles/MEMBER_PARLIAMENT",
            "organization": "org/ep-9",
            "memberDuring": {"startDate": "2019-07-02", "endDate": "2024-07-15"},
        },
        {
            "role": "def/ep-roles/MEMBER_PARLIAMENT",
            "organization": "org/ep-5",
            "memberDuring": {"startDate": "2002-06-17", "endDate": "2002-07-02"},
        },
        {
            "role": "def/ep-roles/MEMBER_PARLIAMENT",
            "organization": "org/ep-10",
            "memberDuring": {"startDate": "2024-07-16"},
        },
        {
            "membershipClassification": "def/ep-entities/NATIONAL_POLITICAL_GROUP",
            "role": "def/ep-roles/MEMBER",
            "organization": "org/6935",
            "memberDuring": {"startDate": "2024-07-16"},
        },
    ],
}


class EluDepuisMepTests(SimpleTestCase):
    def test_construit_identifiant_et_defaults_depuis_une_fixture_reelle(self):
        identifiant_source, defaults = elu_depuis_mep(_MEP_KELLER)

        self.assertEqual(identifiant_source, "UE22858")
        self.assertEqual(
            defaults,
            {
                "nom": "Keller",
                "prenom": "Fabienne",
                "chambre": "UE",
                "circonscription": "",
                "departement_nom": "",
                "numero_circonscription": None,
                "date_debut_mandat": "2024-07-16",
                "date_fin_mandat": None,
                "mandat_en_cours": True,
                "date_naissance": None,
                "lieu_naissance": "",
                "email": "",
                "url_photo_source": "",
            },
        )

    def test_biographie_contact_et_photo(self):
        # Champs réels de /meps/{id} (eurodéputé 5565).
        detail = dict(
            _MEP_KELLER,
            bday="1958-05-11",
            placeOfBirth="Neuilly sur Seine",
            hasEmail="mailto:brice.hortefeux@europarl.europa.eu",
            img="https://www.europarl.europa.eu/mepphoto/5565.jpg",
        )
        _, defaults = elu_depuis_mep(detail)
        self.assertEqual(defaults["date_naissance"], "1958-05-11")
        self.assertEqual(defaults["lieu_naissance"], "Neuilly sur Seine")
        self.assertEqual(defaults["email"], "brice.hortefeux@europarl.europa.eu")
        self.assertEqual(defaults["url_photo_source"], "https://www.europarl.europa.eu/mepphoto/5565.jpg")

    def test_retient_le_mandat_parlement_en_cours_pas_le_premier(self):
        # _MEP_KELLER porte 3 memberships MEMBER_PARLIAMENT (mandats 2002,
        # 2019-2024, 2024-en cours) : vérifie que celle sans endDate est
        # retenue, pas la première de la liste.
        _, defaults = elu_depuis_mep(_MEP_KELLER)

        self.assertEqual(defaults["date_debut_mandat"], "2024-07-16")

    def test_none_si_aucun_mandat_parlement_en_cours(self):
        mep_sans_mandat_en_cours = {
            "identifier": "1",
            "familyName": "Ancien",
            "givenName": "Test",
            "hasMembership": [
                {
                    "role": "def/ep-roles/MEMBER_PARLIAMENT",
                    "organization": "org/ep-9",
                    "memberDuring": {"startDate": "2019-07-02", "endDate": "2024-07-15"},
                },
            ],
        }

        self.assertIsNone(elu_depuis_mep(mep_sans_mandat_en_cours))


class CloreMandatsAbsentsTests(SimpleTestCase):
    # Mock de l'ORM plutôt qu'un TestCase : le rôle applicatif qvq n'a pas
    # CREATEDB, seuls les SimpleTestCase tournent (voir docs/architecture.md).
    @mock.patch("apps.elus.tasks.Elu.objects")
    def test_clos_les_elus_de_la_chambre_absents_de_la_source(self, objects):
        chaine = objects.filter.return_value.exclude.return_value
        chaine.update.return_value = 61

        self.assertEqual(_clore_mandats_absents("SENAT", {"19002R", "21035W"}), 61)
        objects.filter.assert_called_once_with(chambre="SENAT", mandat_en_cours=True)
        objects.filter.return_value.exclude.assert_called_once_with(
            identifiant_source__in={"19002R", "21035W"}
        )
        chaine.update.assert_called_once_with(mandat_en_cours=False)

    @mock.patch("apps.elus.tasks.Elu.objects")
    def test_ne_clot_rien_si_la_source_ne_renvoie_aucun_actif(self, objects):
        # Garde-fou : une source vide (format changé, réponse tronquée) ne
        # doit pas faire basculer toute une chambre en "ancien mandat".
        self.assertEqual(_clore_mandats_absents("SENAT", set()), 0)
        objects.filter.assert_not_called()


class MandatSansDumpTests(SimpleTestCase):
    DEBUT = date(2026, 10, 1)

    def test_mandat_en_cours_garde_ses_dates(self):
        en_base = {"en_cours": True, "date_debut": date(2023, 10, 2), "date_fin": None}

        self.assertEqual(
            mandat_sans_dump(en_base, self.DEBUT),
            {"date_debut": date(2023, 10, 2), "date_fin": None},
        )

    def test_nouveau_senateur_commence_au_renouvellement(self):
        self.assertEqual(
            mandat_sans_dump(None, self.DEBUT), {"date_debut": self.DEBUT, "date_fin": None}
        )

    def test_ancien_senateur_reelu_commence_au_renouvellement(self):
        en_base = {
            "en_cours": False,
            "date_debut": date(2014, 10, 1),
            "date_fin": date(2020, 9, 30),
        }

        self.assertEqual(
            mandat_sans_dump(en_base, self.DEBUT), {"date_debut": self.DEBUT, "date_fin": None}
        )



class NormalisationDepartementTests(SimpleTestCase):
    """Elu.departement_nom doit égaler Circonscription.departement_nom.

    Sinon "Trouver mes élus" ne retrouve pas l'élu : les député·es de La
    Réunion (libellé "Réunion" à l'AN) n'y apparaissaient jamais.
    """

    def test_alias_connus(self):
        self.assertEqual(normaliser_departement("Réunion"), "La Réunion")
        self.assertEqual(
            normaliser_departement("Alpes de Haute-Provence"), "Alpes-de-Haute-Provence"
        )

    def test_alias_du_pacifique(self):
        # Libellé AN (majuscule) et libellé Sénat ramenés à ceux des contours OSM.
        self.assertEqual(normaliser_departement("Polynésie Française"), "Polynésie française")
        self.assertEqual(normaliser_departement("Iles Wallis et Futuna"), "Wallis-et-Futuna")
        # Un sénateur par île : rapprochés via TerritoireSenatorial, pas aliasés.
        self.assertEqual(normaliser_departement("Saint-Martin"), "Saint-Martin")

    def test_libelle_sans_alias_inchange(self):
        self.assertEqual(normaliser_departement("Hérault"), "Hérault")
        self.assertEqual(normaliser_departement(""), "")

    def test_depute_de_la_reunion(self):
        acteur = {
            "uid": "PA0000001",
            "etatCivil": {"ident": {"prenom": "Jeanne", "nom": "Exemple"}},
            "mandats": {
                "mandat": [
                    {
                        "legislature": "16",
                        "typeOrgane": "ASSEMBLEE",
                        "dateDebut": "2022-06-19",
                        "dateFin": "2024-06-09",
                        "election": {"lieu": {"departement": "Réunion", "numCirco": "3"}},
                    }
                ]
            },
        }

        _, defaults = elu_depuis_acteur_legislature(acteur, "16")

        self.assertEqual(defaults["departement_nom"], "La Réunion")
        self.assertEqual(defaults["numero_circonscription"], 3)

    def test_senateur_des_alpes_de_haute_provence(self):
        general_row = {
            "Matricule": "00000X",
            "Nom_usuel": "Exemple",
            "Prenom_usuel": "Jean",
            "Circonscription": "Alpes de Haute-Provence",
        }

        _, defaults = elu_depuis_senateur(general_row, None, mandat_en_cours=True)

        self.assertEqual(defaults["departement_nom"], "Alpes-de-Haute-Provence")
        # Le libellé d'affichage reste celui de la source.
        self.assertEqual(defaults["circonscription"], "Alpes de Haute-Provence")


class DepartementDepuisLibelleTests(SimpleTestCase):
    """Rattrapage du département des ancien·nes élu·es (migration 0013)."""

    def setUp(self):
        migration = import_module("apps.elus.migrations.0013_departement_anciens_elus")
        self.decomposer = migration.departement_depuis_libelle

    def test_depute(self):
        self.assertEqual(self.decomposer("AN", "Ain (5e circonscription)"), ("Ain", 5))
        self.assertEqual(
            self.decomposer("AN", "Haute-Corse (1re circonscription)"), ("Haute-Corse", 1)
        )

    def test_depute_avec_alias(self):
        self.assertEqual(
            self.decomposer("AN", "Réunion (2e circonscription)"), ("La Réunion", 2)
        )

    def test_senateur(self):
        self.assertEqual(self.decomposer("SENAT", "Martinique"), ("Martinique", None))
        self.assertEqual(
            self.decomposer("SENAT", "Alpes de Haute-Provence"),
            ("Alpes-de-Haute-Provence", None),
        )

    def test_libelle_inexploitable_laisse_tel_quel(self):
        self.assertIsNone(self.decomposer("AN", ""))
        self.assertIsNone(self.decomposer("AN", "Ain"))


# Extrait réel de l'archive des députés actifs AMO10 (acteur PA605782,
# Laurent Marcangeli) : état civil, profession, adresses, lien HATVP, mandat
# de député et commission permanente. Champs non utilisés retirés.
_ACTEUR_MARCANGELI = {
    "uid": "PA605782",
    "etatCivil": {
        "ident": {"civ": "M.", "prenom": "Laurent", "nom": "Marcangeli"},
        "infoNaissance": {
            "dateNais": "1980-12-10",
            "villeNais": "Ajaccio",
            "depNais": "Corse-du-Sud",
            "paysNais": "France",
        },
    },
    "profession": {"libelleCourant": "(41) - Avocat"},
    "uri_hatvp": "https://www.hatvp.fr/pages_nominatives/marcangeli-laurent",
    "adresses": {
        "adresse": [
            {"typeLibelle": "Adresse officielle", "valElec": None},
            {"typeLibelle": "Mèl", "valElec": "laurent.marcangeli@assemblee-nationale.fr"},
        ]
    },
    "mandats": {
        "mandat": [
            {
                "typeOrgane": "ASSEMBLEE",
                "legislature": "17",
                "dateDebut": "2024-07-07",
                "dateFin": None,
                "election": {"lieu": {"departement": "Corse-du-Sud", "numCirco": "1"}},
            },
            {
                "typeOrgane": "COMPER",
                "dateDebut": "2024-07-20",
                "dateFin": None,
                "organes": {"organeRef": "PO59046"},
                "infosQualite": {"libQualite": "Membre", "libQualiteSex": "Membre"},
            },
            {
                "typeOrgane": "COMPER",
                "dateDebut": "2022-07-07",
                "dateFin": "2024-06-09",
                "organes": {"organeRef": "PO59051"},
                "infosQualite": {"libQualite": "Membre"},
            },
            {"typeOrgane": "GP", "dateDebut": "2024-07-07", "dateFin": None},
        ]
    },
}


class EluDepuisActeurTests(SimpleTestCase):
    def test_biographie_contact_et_photo(self):
        identifiant, defaults = elu_depuis_acteur(_ACTEUR_MARCANGELI)
        self.assertEqual(identifiant, "PA605782")
        self.assertEqual(defaults["date_naissance"], "1980-12-10")
        self.assertEqual(defaults["lieu_naissance"], "Ajaccio (Corse-du-Sud)")
        # Le code de nomenclature est retiré.
        self.assertEqual(defaults["profession"], "Avocat")
        self.assertEqual(defaults["email"], "laurent.marcangeli@assemblee-nationale.fr")
        self.assertEqual(
            defaults["url_hatvp"], "https://www.hatvp.fr/pages_nominatives/marcangeli-laurent"
        )
        self.assertEqual(
            defaults["url_photo_source"],
            "https://www.assemblee-nationale.fr/dyn/static/tribun/17/photos/carre/605782.jpg",
        )

    def test_sans_mail_ni_profession(self):
        acteur = dict(
            _ACTEUR_MARCANGELI, adresses={"adresse": {"typeLibelle": "Mèl", "valElec": None}}
        )
        del acteur["profession"]
        _, defaults = elu_depuis_acteur(acteur)
        self.assertEqual((defaults["email"], defaults["profession"]), ("", ""))

    def test_commissions_en_cours_seulement(self):
        self.assertEqual(
            commissions_depuis_acteur(_ACTEUR_MARCANGELI), [("PO59046", "Membre", "2024-07-20")]
        )

    def test_qualite_declinee_selon_le_genre(self):
        acteur = {
            "mandats": {
                "mandat": {
                    "typeOrgane": "COMPER",
                    "organes": {"organeRef": "PO59048"},
                    "infosQualite": {"libQualite": "Président", "libQualiteSex": "Présidente"},
                }
            }
        }
        self.assertEqual(commissions_depuis_acteur(acteur), [("PO59048", "Présidente", None)])


class LieuDeNaissanceTests(SimpleTestCase):
    def test_en_france(self):
        self.assertEqual(
            lieu_de_naissance("Ajaccio", "Corse-du-Sud", "France"), "Ajaccio (Corse-du-Sud)"
        )

    def test_a_l_etranger(self):
        self.assertEqual(lieu_de_naissance("Alger", None, "Algérie"), "Alger (Algérie)")

    def test_paris_sans_redite(self):
        self.assertEqual(lieu_de_naissance("Paris", "Paris", "France"), "Paris")

    def test_rien_de_connu(self):
        self.assertEqual(lieu_de_naissance(None, "", None), "")


class GroupesEtCollaborateursTests(SimpleTestCase):
    def test_organe_groupe(self):
        self.assertEqual(
            groupe_depuis_organe({"uid": "PO851869", "codeType": "GA", "libelle": "France-Macédoine du Nord"}),
            ("PO851869", {"type": "GA", "libelle": "France-Macédoine du Nord"}),
        )
        # Groupe politique : ce n'est pas un groupe d'études.
        self.assertIsNone(groupe_depuis_organe({"uid": "PO845401", "codeType": "GP"}))

    def test_groupes_en_cours_bureau_prioritaire(self):
        def mandat(type_organe, uid, qualite, date_fin=None):
            return {
                "typeOrgane": type_organe,
                "organes": {"organeRef": uid},
                "infosQualite": {"libQualite": qualite},
                "dateFin": date_fin,
            }

        acteur = {
            "mandats": {
                "mandat": [
                    mandat("GA", "PO1", "Vice-Président"),
                    mandat("GA", "PO1", "Membre"),
                    mandat("GE", "PO2", "Membre"),
                    mandat("GE", "PO2", "Secrétaire"),
                    mandat("GE", "PO3", "Membre", "2025-01-01"),
                    mandat("GEVI", ["PO4", "PO5"], "Membre"),
                    mandat("COMPER", "PO6", "Membre"),
                ]
            }
        }
        self.assertEqual(groupes_depuis_acteur(acteur), {"PO1": "Vice-Président", "PO2": "Secrétaire"})
        self.assertEqual(groupes_depuis_acteur({"mandats": None}), {})

    def _acteur(self, collaborateurs):
        return {"mandats": {"mandat": {"typeOrgane": "ASSEMBLEE", "collaborateurs": collaborateurs}}}

    def test_collaborateurs(self):
        un = {"qualite": "Mme", "prenom": "Prénom", "nom": "Fictif", "dateDebut": None, "dateFin": None}
        attendu = [{"civilite": "Mme", "prenom": "Prénom", "nom": "Fictif"}]
        # Un seul élément : un objet au lieu d'une liste.
        self.assertEqual(collaborateurs_depuis_acteur(self._acteur({"collaborateur": un})), attendu)
        self.assertEqual(collaborateurs_depuis_acteur(self._acteur({"collaborateur": [un, un]})), attendu)
        parti = {**un, "dateFin": "2025-01-01"}
        self.assertEqual(collaborateurs_depuis_acteur(self._acteur({"collaborateur": [parti]})), [])

    def test_sans_collaborateur(self):
        for vide in (None, [None, None], {"collaborateur": None}, {"collaborateur": [None]}):
            self.assertEqual(collaborateurs_depuis_acteur(self._acteur(vide)), [])


class CommissionsTests(SimpleTestCase):
    def test_organe_commission_permanente(self):
        organe = {
            "uid": "PO59046",
            "codeType": "COMPER",
            "libelle": "Commission de la défense nationale et des forces armées",
            "libelleAbrege": "Défense",
        }
        self.assertEqual(
            commission_depuis_organe(organe),
            (
                "PO59046",
                {
                    "chambre": "AN",
                    "libelle": "Commission de la défense nationale et des forces armées",
                    "libelle_abrege": "Défense",
                },
            ),
        )

    def test_autre_organe_ignore(self):
        self.assertIsNone(commission_depuis_organe({"uid": "PO845401", "codeType": "GP"}))

    def test_commission_d_un_senateur(self):
        self.assertEqual(
            commission_depuis_senateur({"Commission_permanente": "commission de la culture"}),
            (
                "SENAT:commission-de-la-culture",
                {"chambre": "SENAT", "libelle": "Commission de la culture", "libelle_abrege": ""},
            ),
        )
        self.assertIsNone(commission_depuis_senateur({"Commission_permanente": None}))


class EluDepuisSenateurBiographieTests(SimpleTestCase):
    def test_champs_d_odsen_general(self):
        # Ligne réelle de ODSEN_GENERAL (matricule 14263U).
        general_row = {
            "Matricule": "14263U",
            "Nom_usuel": "Abate",
            "Prenom_usuel": "Patrick",
            "Circonscription": "Moselle",
            "Date_naissance": "1956/12/28 00:00:00",
            "Courrier_electronique": "p.abate@senat.fr",
            "Description_de_la_profession": "Professeur",
        }
        _, defaults = elu_depuis_senateur(general_row, None, mandat_en_cours=False)
        self.assertEqual(defaults["date_naissance"], date(1956, 12, 28))
        self.assertEqual(defaults["email"], "p.abate@senat.fr")
        self.assertEqual(defaults["profession"], "Professeur")

    def test_mail_non_public(self):
        general_row = {
            "Matricule": "83008P",
            "Nom_usuel": "Abadie",
            "Prenom_usuel": "François",
            "Courrier_electronique": "Non public",
        }
        _, defaults = elu_depuis_senateur(general_row, None, mandat_en_cours=False)
        self.assertEqual(defaults["email"], "")

    def test_dump_de_repli_n_efface_rien(self):
        # Le format de repli n'a pas ces colonnes : elles ne sont pas écrites.
        general_row = {"Matricule": "83008P", "Nom_usuel": "Abadie", "Prenom_usuel": "François"}
        _, defaults = elu_depuis_senateur(general_row, None, mandat_en_cours=False)
        self.assertFalse({"date_naissance", "email", "profession"} & defaults.keys())


class PhotoACopierTests(SimpleTestCase):
    URL = "https://www.assemblee-nationale.fr/dyn/static/tribun/17/photos/carre/605782.jpg"

    def test_sans_adresse(self):
        self.assertFalse(photo_a_copier("", None))

    def test_pas_encore_copiee(self):
        self.assertTrue(photo_a_copier(self.URL, None))

    def test_copie_recente_gardee(self):
        self.assertFalse(photo_a_copier(self.URL, (self.URL, timezone.now() - timedelta(days=1))))

    def test_copie_ancienne_ou_adresse_changee(self):
        ancienne = timezone.now() - DUREE_VALIDITE_PHOTO - timedelta(days=1)
        self.assertTrue(photo_a_copier(self.URL, (self.URL, ancienne)))
        self.assertTrue(photo_a_copier(self.URL, ("https://ailleurs.example/photo.jpg", timezone.now())))


class IdentifiantDepuisWikidataTests(SimpleTestCase):
    def test_trois_chambres(self):
        self.assertEqual(identifiant_source_depuis_wikidata("AN", "605782"), "PA605782")
        self.assertEqual(identifiant_source_depuis_wikidata("UE", "5565"), "UE5565")
        # Chemin réel de la page senat.fr (P1808), terminé par le matricule.
        self.assertEqual(
            identifiant_source_depuis_wikidata("SENAT", "senateur/abate_patrick14263u"), "14263U"
        )

    def test_forme_inattendue(self):
        self.assertIsNone(identifiant_source_depuis_wikidata("AN", "PA605782"))
        self.assertIsNone(identifiant_source_depuis_wikidata("SENAT", "senateur/sans-matricule"))
