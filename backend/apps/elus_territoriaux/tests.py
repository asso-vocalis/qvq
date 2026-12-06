from datetime import date

from django.test import SimpleTestCase

from .tasks import (
    _hash_identifiant,
    _normalise_texte,
    cle_identite,
    commune_referentiel_depuis_ligne_cog,
    elu_territorial_depuis_ligne_commune,
    elu_territorial_depuis_ligne_departemental,
    elu_territorial_depuis_ligne_epci,
    elu_territorial_depuis_ligne_regional,
    parlementaires_par_cle,
)

# Ligne réelle (fichier elus-conseiller-municipal-cm.csv, RNE, téléchargée le
# 2026-09-06) : commune 01001 L'Abergement-Clémenciat, la maire en exercice
# (Libellé de la fonction = "Maire").
_LIGNE_CM_MAIRE = {
    "Code du département": "01",
    "Libellé du département": "Ain",
    "Code de la collectivité à statut particulier": "",
    "Libellé de la collectivité à statut particulier": "",
    "Code de la commune": "01001",
    "Libellé de la commune": "L'Abergement-Clémenciat",
    "Nom de l'élu": "EVALET TAPONAT",
    "Prénom de l'élu": "Line",
    "Code sexe": "F",
    "Date de naissance": "1967-07-22",
    "Code de la catégorie socio-professionnelle": "38",
    "Libellé de la catégorie socio-professionnelle": "Ingénieur et cadre technique d'entreprise",
    "Date de début du mandat": "2026-03-15",
    "Libellé de la fonction": "Maire",
    "Date de début de la fonction": "2026-03-23",
    "Code nationalité": "FR",
}

# Ligne réelle, même fichier/commune : conseillère municipale simple, Libellé
# de la fonction vide (pas d'adjointe).
_LIGNE_CM_CONSEILLERE_SIMPLE = {
    "Code du département": "01",
    "Libellé du département": "Ain",
    "Code de la collectivité à statut particulier": "",
    "Libellé de la collectivité à statut particulier": "",
    "Code de la commune": "01001",
    "Libellé de la commune": "L'Abergement-Clémenciat",
    "Nom de l'élu": "ARMANDO",
    "Prénom de l'élu": "Chantal",
    "Code sexe": "F",
    "Date de naissance": "1972-06-02",
    "Code de la catégorie socio-professionnelle": "37",
    "Libellé de la catégorie socio-professionnelle": "Cadre administratif et commercial d'entreprise",
    "Date de début du mandat": "2026-03-15",
    "Libellé de la fonction": "",
    "Date de début de la fonction": "",
    "Code nationalité": "FR",
}

# Ligne réelle (fichier elus-conseiller-communautaire-epci.csv, RNE,
# téléchargée le 2026-09-06) : conseiller communautaire de la Cc Rives de
# l'Ain-Pays du Cerdon (SIREN 200029999), représentant la commune de
# Boyeux-Saint-Jérôme, vice-président du conseil communautaire.
_LIGNE_EPCI_VICE_PRESIDENT = {
    "Code du département": "01",
    "Libellé du département": "Ain",
    "Code de la collectivité à statut particulier": "",
    "Libellé de la collectivité à statut particulier": "",
    "N° SIREN": "200029999",
    "Libellé de l'EPCI": "Cc Rives De L'Ain-Pays Du Cerdon",
    "Code de la commune de rattachement": "01056",
    "Libellé de la commune de rattachement": "Boyeux-Saint-Jérôme",
    "Nom de l'élu": "TURPIN",
    "Prénom de l'élu": "Juvénal",
    "Code sexe": "M",
    "Date de naissance": "1973-12-23",
    "Code de la catégorie socio-professionnelle": "37",
    "Libellé de la catégorie socio-professionnelle": "Cadre administratif et commercial d'entreprise",
    "Date de début du mandat": "2026-03-15",
    "Libellé de la fonction": "5eme Vice-président du conseil communautaire",
    "Date de début de la fonction": "2026-03-15",
}

# Ligne réelle (fichier elus-conseiller-departemental-cd.csv, RNE,
# téléchargée le 2026-09-06) : conseiller départemental de l'Ain, canton
# d'Ambérieu-en-Bugey, Libellé de la fonction vide (conseiller simple).
_LIGNE_CD_CONSEILLER_SIMPLE = {
    "Code du département": "01",
    "Libellé du département": "Ain",
    "Code du canton": "0101",
    "Libellé du canton": "Ambérieu-En-Bugey",
    "Nom de l'élu": "BRUNET",
    "Prénom de l'élu": "Joël",
    "Code sexe": "M",
    "Date de naissance": "1955-05-02",
    "Code de la catégorie socio-professionnelle": "74",
    "Libellé de la catégorie socio-professionnelle": "Ancien cadre",
    "Date de début du mandat": "2021-07-01",
    "Libellé de la fonction": "",
    "Date de début de la fonction": "",
}

# Ligne réelle (fichier elus-conseiller-regional-cr.csv, RNE, téléchargée le
# 2026-09-06) : conseiller régional d'Auvergne-Rhône-Alpes, section
# départementale "1"/Ain — code volontairement différent du format "01" du
# Code du département des 3 autres fichiers (voir le commentaire de
# EluTerritorial.section_departementale_code).
_LIGNE_CR_CONSEILLER_SIMPLE = {
    "Code de la région": "84",
    "Libellé de la région": "Auvergne-Rhône-Alpes",
    "Code de la section départementale": "1",
    "Libellé de la section départementale": "Ain",
    "Nom de l'élu": "BRETON",
    "Prénom de l'élu": "Xavier",
    "Code sexe": "M",
    "Date de naissance": "1962-11-25",
    "Code de la catégorie socio-professionnelle": "33",
    "Libellé de la catégorie socio-professionnelle": "Cadre de la fonction publique",
    "Date de début du mandat": "2021-07-02",
    "Libellé de la fonction": "",
    "Date de début de la fonction": "",
}


class EluTerritorialDepuisLigneCommuneTests(SimpleTestCase):
    def test_maire_est_detectee_comme_fonction_executive(self):
        identifiant_source, defaults = elu_territorial_depuis_ligne_commune(_LIGNE_CM_MAIRE)

        self.assertEqual(defaults["fonction"], "Maire")
        self.assertTrue(defaults["fonction_executive"])
        self.assertEqual(defaults["commune_code"], "01001")
        self.assertEqual(defaults["commune_nom"], "L'Abergement-Clémenciat")
        self.assertEqual(defaults["date_naissance"].isoformat(), "1967-07-22")

    def test_conseillere_simple_sans_fonction_par_defaut(self):
        # Vérifie la décision de ne jamais réécrire une fonction vide avec une
        # valeur par défaut inventée (voir le commentaire du champ `fonction`
        # sur EluTerritorial).
        _, defaults = elu_territorial_depuis_ligne_commune(_LIGNE_CM_CONSEILLERE_SIMPLE)

        self.assertEqual(defaults["fonction"], "")
        self.assertFalse(defaults["fonction_executive"])

    def test_nom_ou_prenom_manquant_renvoie_none(self):
        ligne = dict(_LIGNE_CM_CONSEILLERE_SIMPLE, **{"Nom de l'élu": ""})
        self.assertIsNone(elu_territorial_depuis_ligne_commune(ligne))

    def test_date_de_naissance_absente_ne_fait_pas_echouer_la_ligne(self):
        ligne = dict(_LIGNE_CM_CONSEILLERE_SIMPLE, **{"Date de naissance": ""})
        resultat = elu_territorial_depuis_ligne_commune(ligne)

        self.assertIsNotNone(resultat)
        self.assertIsNone(resultat[1]["date_naissance"])


class EluTerritorialDepuisLigneEpciTests(SimpleTestCase):
    def test_commune_de_rattachement_distincte_de_lepci(self):
        _, defaults = elu_territorial_depuis_ligne_epci(_LIGNE_EPCI_VICE_PRESIDENT)

        self.assertEqual(defaults["commune_code"], "01056")
        self.assertEqual(defaults["commune_nom"], "Boyeux-Saint-Jérôme")
        self.assertEqual(defaults["epci_siren"], "200029999")
        self.assertEqual(defaults["epci_nom"], "Cc Rives De L'Ain-Pays Du Cerdon")
        self.assertTrue(defaults["fonction_executive"])


class EluTerritorialDepuisLigneDepartementaleTests(SimpleTestCase):
    def test_conseiller_simple(self):
        _, defaults = elu_territorial_depuis_ligne_departemental(_LIGNE_CD_CONSEILLER_SIMPLE)

        self.assertEqual(defaults["canton_code"], "0101")
        self.assertEqual(defaults["canton_nom"], "Ambérieu-En-Bugey")
        self.assertFalse(defaults["fonction_executive"])


class EluTerritorialDepuisLigneRegionaleTests(SimpleTestCase):
    def test_section_departementale_distincte_du_code_departement(self):
        # Test de non-régression sur le piège identifié lors de la
        # conception de ce connecteur : "1" (section départementale) n'est
        # pas "01" (Code du département classique).
        _, defaults = elu_territorial_depuis_ligne_regional(_LIGNE_CR_CONSEILLER_SIMPLE)

        self.assertEqual(defaults["section_departementale_code"], "1")
        self.assertEqual(defaults["section_departementale_nom"], "Ain")
        self.assertNotIn("departement_code", defaults)
        self.assertEqual(defaults["region_code"], "84")


class NormaliseTexteTests(SimpleTestCase):
    def test_retire_espaces_et_accents_et_met_en_majuscules(self):
        self.assertEqual(_normalise_texte("  Évalet-Taponat "), "EVALET-TAPONAT")


class HashIdentifiantTests(SimpleTestCase):
    def test_robuste_a_la_casse_et_aux_espaces(self):
        from datetime import date

        cle_1 = _hash_identifiant("COMMUNE", "01001", "Evalet Taponat", "Line", date(1967, 7, 22))
        cle_2 = _hash_identifiant("COMMUNE", " 01001 ", "EVALET TAPONAT", "line", date(1967, 7, 22))

        self.assertEqual(cle_1, cle_2)

    def test_echelon_different_produit_des_cles_distinctes(self):
        # Cumul de mandats : une même personne (même nom/prénom/date de
        # naissance) élue à deux échelons différents doit rester deux lignes
        # distinctes en base, pas fusionnées par la clé de rapprochement.
        from datetime import date

        cle_commune = _hash_identifiant("COMMUNE", "01001", "Dupont", "Jean", date(1970, 1, 1))
        cle_departement = _hash_identifiant("DEPARTEMENT", "0101", "Dupont", "Jean", date(1970, 1, 1))

        self.assertNotEqual(cle_commune, cle_departement)


# Ligne réelle (fichier v_commune_2026.csv, COG INSEE, téléchargée le
# 2026-09-07) : Ambérieu-en-Bugey (Ain) — même commune que
# _LIGNE_CD_CONSEILLER_SIMPLE ci-dessus, utilisée pour vérifier que le format
# de code canton du COG ("CAN") est bien identique à celui du RNE
# (EluTerritorial.canton_code), voir CommuneReferentiel.
_LIGNE_COG_AMBERIEU_EN_BUGEY = {
    "TYPECOM": "COM",
    "COM": "01004",
    "REG": "84",
    "DEP": "01",
    "CTCD": "01D",
    "ARR": "011",
    "TNCC": "1",
    "NCC": "AMBERIEU EN BUGEY",
    "NCCENR": "Ambérieu-en-Bugey",
    "LIBELLE": "Ambérieu-en-Bugey",
    "CAN": "0101",
    "COMPARENT": "",
}

# Ligne réelle, même fichier : Paris (pseudo-canton couvrant la commune
# entière, la ville n'étant pas découpée en cantons électifs classiques).
_LIGNE_COG_PARIS = {
    "TYPECOM": "COM",
    "COM": "75056",
    "REG": "11",
    "DEP": "75",
    "CTCD": "75C",
    "ARR": "751",
    "TNCC": "0",
    "NCC": "PARIS",
    "NCCENR": "Paris",
    "LIBELLE": "Paris",
    "CAN": "7599",
    "COMPARENT": "",
}


class CommuneReferentielDepuisLigneCogTests(SimpleTestCase):
    def test_construit_commune_code_et_defaults(self):
        commune_code, defaults = commune_referentiel_depuis_ligne_cog(_LIGNE_COG_AMBERIEU_EN_BUGEY)

        self.assertEqual(commune_code, "01004")
        self.assertEqual(defaults["departement_code"], "01")
        self.assertEqual(defaults["region_code"], "84")
        self.assertEqual(defaults["canton_code"], "0101")

    def test_pseudo_canton_paris(self):
        # Paris n'est pas découpée en cantons électifs classiques : le COG
        # lui attribue un pseudo-canton couvrant la commune entière — traité
        # comme un canton normal ici, aucun cas particulier nécessaire.
        _, defaults = commune_referentiel_depuis_ligne_cog(_LIGNE_COG_PARIS)

        self.assertEqual(defaults["canton_code"], "7599")

    def test_meme_format_de_canton_que_le_rne(self):
        # Non-régression : le canton du COG ("CAN") doit rester comparable
        # tel quel à EluTerritorial.canton_code (RNE), sans transformation —
        # vérifié empiriquement sur une même commune réelle (Ambérieu-en-
        # Bugey, Ain) issue des deux sources indépendamment. Si ce test
        # casse après une mise à jour du COG ou du RNE, les deux sources ont
        # divergé de format et CommuneReferentiel a besoin d'une
        # normalisation avant tout rapprochement (voir _nom_elu_sans_particule
        # dans apps.scrutins pour un précédent du même type de risque).
        _, defaults_cog = commune_referentiel_depuis_ligne_cog(_LIGNE_COG_AMBERIEU_EN_BUGEY)
        _, defaults_rne = elu_territorial_depuis_ligne_departemental(_LIGNE_CD_CONSEILLER_SIMPLE)

        self.assertEqual(defaults_cog["canton_code"], defaults_rne["canton_code"])

    def test_code_commune_manquant_ignore_la_ligne(self):
        self.assertIsNone(commune_referentiel_depuis_ligne_cog({"COM": "", "DEP": "01", "REG": "84", "CAN": "0101"}))


class CleIdentiteTests(SimpleTestCase):
    NAISSANCE = date(1994, 8, 12)

    def test_casse_accents_et_tirets(self):
        self.assertEqual(
            cle_identite("DE LÉPINAU", "Jean-Hervé", self.NAISSANCE),
            cle_identite("de Lepinau", "jean herve", self.NAISSANCE),
        )

    def test_autre_prenom_ou_autre_date(self):
        cle = cle_identite("Vigier", "Jean-Pierre", self.NAISSANCE)
        self.assertNotEqual(cle, cle_identite("Vigier", "Peter", self.NAISSANCE))
        self.assertNotEqual(cle, cle_identite("Vigier", "Jean-Pierre", date(1994, 8, 13)))

    def test_incomplete(self):
        self.assertIsNone(cle_identite("Vigier", "Jean", None))
        self.assertIsNone(cle_identite("Vigier", "", self.NAISSANCE))

    def test_cle_partagee_ecartee(self):
        autre = date(1970, 1, 1)
        cles = parlementaires_par_cle(
            [(1, "A", "B", self.NAISSANCE), (2, "a", "b", self.NAISSANCE), (3, "A", "B", autre)]
        )
        self.assertEqual(list(cles.values()), [3])
