from datetime import date
from unittest import mock

from django import forms
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase

from apps.elus.models import Elu

from .admin import PartiAdminForm, type_mime_logo
from .models import AppartenancePartis, Parti
from .tasks import (
    _appartenances_nationales_depuis_mep,
    appartenance_depuis_histogroupe,
    appartenances_depuis_acteur,
    importer_partis_depuis_senat,
    parti_depuis_histogroupe,
    parti_depuis_organe,
    parti_national_depuis_membership,
)


class PartiDepuisHistogroupeTests(SimpleTestCase):
    def test_construit_sigle_et_defaults_sans_couleur(self):
        # Échantillon réel de ODSEN_HISTOGROUPES.json (data.senat.fr, matricule
        # 83008P), récupéré lors de la conception du connecteur Sénat.
        row = {
            "Matricule": "83008P",
            "Code_du_groupe_politique": "RDSE",
            "Nom_court_du_groupe_politique": "Groupe du RDSE",
            "Date_de_debut_d_appartenance": None,
            "Date_de_fin_d_appartenance": "2001/03/02 00:00:00",
        }

        sigle, defaults = parti_depuis_histogroupe(row)

        self.assertEqual(sigle, "RDSE")
        # Pas de "couleur" dans defaults : la source Sénat n'en fournit
        # aucune, l'inclure écraserait une couleur choisie manuellement.
        self.assertEqual(defaults, {"nom": "Groupe du RDSE"})

    def test_renvoie_none_sans_code_de_groupe(self):
        self.assertIsNone(parti_depuis_histogroupe({"Matricule": "83008P"}))


class AppartenanceDepuisHistogroupeTests(SimpleTestCase):
    def test_construit_le_quadruplet_avec_date_debut_absente(self):
        row = {
            "Matricule": "83008P",
            "Code_du_groupe_politique": "RDSE",
            "Date_de_debut_d_appartenance": None,
            "Date_de_fin_d_appartenance": "2001/03/02 00:00:00",
        }

        resultat = appartenance_depuis_histogroupe(row)

        self.assertEqual(resultat, ("83008P", "RDSE", None, date(2001, 3, 2)))

    def test_une_date_de_fin_future_vaut_appartenance_en_cours(self):
        # Cas réel (matricule 21033Y) : appartenance en cours datée d'une fin
        # au 27/11/2029.
        row = {
            "Matricule": "21033Y",
            "Code_du_groupe_politique": "LREM",
            "Date_de_debut_d_appartenance": "2023/10/03 00:00:00",
            "Date_de_fin_d_appartenance": "2029/11/27 00:00:00",
        }

        resultat = appartenance_depuis_histogroupe(row, aujourd_hui=date(2026, 10, 13))

        self.assertEqual(resultat, ("21033Y", "LREM", date(2023, 10, 3), None))


def _ligne_histogroupe(matricule, sigle, debut, fin=None):
    return {
        "Matricule": matricule,
        "Code_du_groupe_politique": sigle,
        "Nom_court_du_groupe_politique": sigle,
        "Date_de_debut_d_appartenance": debut,
        "Date_de_fin_d_appartenance": fin,
    }


class PartiDepuisOrganeTests(SimpleTestCase):
    def test_garde_l_identifiant_de_l_organe(self):
        organe = {"codeType": "GP", "uid": "PO845439", "libelle": "Écologiste et Social",
                  "libelleAbrege": "EcoS", "couleurAssociee": "#77AA79"}

        self.assertEqual(
            parti_depuis_organe(organe),
            ("EcoS", {"nom": "Écologiste et Social", "identifiant_an": "PO845439", "couleur": "#77AA79"}),
        )


class AppartenancesDepuisActeurTests(SimpleTestCase):
    def test_qualite_accordee_dans_le_groupe(self):
        acteur = {
            "uid": {"#text": "PA1"},
            "mandats": {"mandat": [
                {
                    "typeOrgane": "GP", "organes": {"organeRef": "PO1"},
                    "dateDebut": "2024-07-18", "dateFin": None,
                    "infosQualite": {"libQualite": "Président du", "libQualiteSex": "Présidente du"},
                },
                {"typeOrgane": "GP", "organes": {"organeRef": "PO2"}, "dateDebut": "2022-06-28", "dateFin": "2024-06-09",
                 "infosQualite": {"libQualite": "Apparenté au", "libQualiteSex": "Apparentée au"}},
                {"typeOrgane": "COMPER", "organes": {"organeRef": "PO3"}, "dateDebut": "2024-07-18"},
            ]},
        }

        self.assertEqual(
            appartenances_depuis_acteur(acteur),
            [("PA1", "PO1", "2024-07-18", None, "Présidente"), ("PA1", "PO2", "2022-06-28", "2024-06-09", "Apparentée")],
        )


class ImporterPartisDepuisSenatTests(TestCase):
    """Synchronisation des appartenances avec la source, sur une vraie base."""

    def setUp(self):
        self.senateur = Elu.objects.create(
            nom="Kanner", prenom="Patrick", chambre="SENAT", identifiant_source="14021P"
        )
        self.absent_de_la_source = Elu.objects.create(
            nom="Poher", prenom="Alain", chambre="SENAT", identifiant_source="13002U"
        )
        aucun = Parti.objects.create(nom="Aucun groupe", sigle="AUCUN")
        AppartenancePartis.objects.create(
            elu=self.senateur, parti=aucun, date_debut=date(2026, 10, 1)
        )
        AppartenancePartis.objects.create(
            elu=self.absent_de_la_source, parti=aucun, date_debut=date(1968, 10, 2)
        )

    def _importer(self, lignes):
        with mock.patch("apps.partis.tasks.sn.iter_appartenances_groupes", return_value=lignes):
            return importer_partis_depuis_senat()

    def test_supprime_l_appartenance_retiree_de_la_source(self):
        resultat = self._importer(
            [_ligne_histogroupe("14021P", "SOC", "2026/10/05 00:00:00")]
        )

        self.assertEqual(resultat["appartenances_supprimees"], 1)
        self.assertEqual(
            list(
                AppartenancePartis.objects.filter(elu=self.senateur).values_list(
                    "parti__sigle", "date_fin"
                )
            ),
            [("SOC", None)],
        )

    def test_ne_touche_pas_a_un_senateur_absent_de_la_source(self):
        self._importer([_ligne_histogroupe("14021P", "SOC", "2026/10/05 00:00:00")])

        self.assertTrue(
            AppartenancePartis.objects.filter(elu=self.absent_de_la_source).exists()
        )

    def test_source_vide_ne_supprime_rien(self):
        resultat = self._importer([])

        self.assertEqual(resultat["appartenances_supprimees"], 0)
        self.assertEqual(AppartenancePartis.objects.count(), 2)


class PartiNationalDepuisMembershipTests(SimpleTestCase):
    def test_privilegie_le_code_court_isversionof_quand_il_existe(self):
        # Échantillon réel de data.europarl.europa.eu/api/v2/corporate-bodies/6935
        # (le groupe national "Renaissance" de Fabienne Keller), récupéré lors
        # du cadrage du connecteur PE.
        organisation = {
            "label": "Ren",
            "isVersionOf": "org/REN",
            "altLabel": {"fr": "Renaissance", "en": "Renaissance"},
        }

        sigle_candidat, defaults = parti_national_depuis_membership(organisation)

        self.assertEqual(sigle_candidat, "REN")
        self.assertEqual(defaults, {"nom": "Renaissance"})

    def test_utilise_le_label_si_isversionof_absent(self):
        # Cas réel constaté : plusieurs groupes nationaux (ex: "PS", "LFI")
        # n'ont pas de code court isVersionOf dans la source.
        organisation = {"label": "PS", "altLabel": {"fr": "PS"}}

        sigle_candidat, defaults = parti_national_depuis_membership(organisation)

        self.assertEqual(sigle_candidat, "PS")
        self.assertEqual(defaults, {"nom": "PS"})

    def test_tronque_le_label_de_secours_trop_long(self):
        # Cas réel constaté : "Mouvement conservateur" (22 caractères, pas
        # de code court isVersionOf) dépassait Parti.sigle (20 caractères),
        # faisait échouer l'upsert en base (StringDataRightTruncation).
        organisation = {"label": "Mouvement conservateur", "altLabel": {"fr": "Mouvement conservateur"}}

        sigle_candidat, defaults = parti_national_depuis_membership(organisation)

        self.assertEqual(len(sigle_candidat), 20)
        self.assertEqual(sigle_candidat, "Mouvement conservate")
        # "nom" (200 caractères max), lui, n'est jamais tronqué.
        self.assertEqual(defaults["nom"], "Mouvement conservateur")

    def test_renvoie_none_pour_sans_parti(self):
        # Cas réel constaté : 2 des 81 eurodéputés français actuels n'ont
        # aucun parti national rattaché côté source PE.
        organisation = {"label": "Sans parti", "altLabel": {"fr": "Sans parti"}}

        self.assertIsNone(parti_national_depuis_membership(organisation))


class AppartenancesNationalesDepuisMepTests(SimpleTestCase):
    def test_ignore_les_memberships_anterieures_a_la_10e_mandature(self):
        # Bug réel constaté en testant contre l'API réelle (Fabienne Keller,
        # id 22858) : une membership NATIONAL_POLITICAL_GROUP de 2002 (mandat
        # ponctuel sans rapport avec 2024-en cours) faisait planter l'upsert
        # Parti sur un libellé de groupe non normalisé trop long — corrigé en
        # filtrant sur la date de début plutôt qu'en important tout
        # l'historique de carrière de l'élu.
        detail = {
            "hasMembership": [
                {
                    "membershipClassification": "def/ep-entities/NATIONAL_POLITICAL_GROUP",
                    "organization": "org/753",
                    "memberDuring": {"startDate": "2002-06-17", "endDate": "2002-07-02"},
                },
                {
                    "membershipClassification": "def/ep-entities/NATIONAL_POLITICAL_GROUP",
                    "organization": "org/5482",
                    "memberDuring": {"startDate": "2019-07-02", "endDate": "2024-07-15"},
                },
                {
                    "membershipClassification": "def/ep-entities/NATIONAL_POLITICAL_GROUP",
                    "organization": "org/6935",
                    "memberDuring": {"startDate": "2024-07-16"},
                },
                # Autre classification : toujours ignorée, même principe que
                # les autres tests de ce module.
                {
                    "membershipClassification": "def/ep-entities/EU_POLITICAL_GROUP",
                    "organization": "org/7035",
                    "memberDuring": {"startDate": "2024-07-16"},
                },
            ]
        }

        resultat = _appartenances_nationales_depuis_mep(detail)

        self.assertEqual(len(resultat), 1)
        self.assertEqual(resultat[0]["organization"], "org/6935")


class LogoPartiAdminTests(SimpleTestCase):
    """Dépôt d'un logo dans l'admin : format reconnu aux premiers octets, taille bornée."""

    def _formulaire(self, contenu):
        fichier = SimpleUploadedFile("logo.png", contenu, content_type="image/png")
        formulaire = PartiAdminForm(data={}, files={"logo_fichier": fichier})
        formulaire.cleaned_data = {"logo_fichier": fichier}
        return formulaire

    def test_formats_acceptes_et_refuses(self):
        self.assertEqual(type_mime_logo(b"\x89PNG\r\n\x1a\n..."), "image/png")
        self.assertEqual(type_mime_logo(b"\xff\xd8\xff\xe0..."), "image/jpeg")
        self.assertEqual(type_mime_logo(b"RIFF\x00\x00\x00\x00WEBPVP8 "), "image/webp")
        # SVG (script possible) et tout autre format : refusés.
        self.assertIsNone(type_mime_logo(b'<svg xmlns="http://www.w3.org/2000/svg">'))
        self.assertIsNone(type_mime_logo(b"GIF89a"))

    def test_logo_trop_lourd_ou_non_image_refuse(self):
        with self.assertRaises(forms.ValidationError):
            self._formulaire(b"\x89PNG\r\n\x1a\n" + b"0" * 600 * 1024).clean_logo_fichier()
        with self.assertRaises(forms.ValidationError):
            self._formulaire(b"<script>alert(1)</script>").clean_logo_fichier()
        self.assertEqual(self._formulaire(b"\x89PNG\r\n\x1a\nxx").clean_logo_fichier()[1], "image/png")
