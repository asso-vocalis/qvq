"""
Imports d'élus contre une vraie base (`TestCase`) : remplacement des
commissions, copie des photos et liens Wikipédia, qui écrivent en base
selon ce que la source renvoie.
Lancés par scripts/verifier.sh ou la CI (voir apps/site/test_base_reelle.py).
"""
from unittest import mock

from django.test import TestCase

from integrations import photos, wikidata

from .models import (
    Collaborateur,
    Commission,
    Elu,
    GroupeParlementaire,
    MembreCommission,
    MembreGroupe,
    PhotoElu,
)
from .tasks import (
    _remplacer_commissions,
    _remplacer_groupes_et_collaborateurs,
    importer_liens_wikipedia,
    importer_photos_elus,
)

URL_AN = "https://www.assemblee-nationale.fr/dyn/static/tribun/17/photos/carre/{}.jpg"


def _elu(identifiant, chambre="AN", **champs):
    return Elu.objects.create(
        nom=f"Nom{identifiant}",
        prenom="Prénom",
        chambre=chambre,
        identifiant_source=identifiant,
        mandat_en_cours=True,
        **champs,
    )


class RemplacerGroupesEtCollaborateursTests(TestCase):
    def setUp(self):
        self.depute = _elu("PA1")
        ancien = GroupeParlementaire.objects.create(identifiant_source="PO1", type="GE", libelle="Dissous")
        MembreGroupe.objects.create(elu=self.depute, groupe=ancien)
        Collaborateur.objects.create(elu=self.depute, prenom="Ancien", nom="Fictif")

    def test_etat_courant_remplace_l_ancien(self):
        nouveau = {"civilite": "M.", "prenom": "Nouveau", "nom": "Fictif"}
        cree = _remplacer_groupes_et_collaborateurs(
            {"PO2": {"type": "GA", "libelle": "France-Testlandie"}},
            {"PA1": {"PO2": "Membre", "PO9": "Membre"}, "PA9": {"PO2": ""}},
            {"PA1": [nouveau], "PA9": [nouveau]},
        )
        self.assertEqual(cree, (1, 1))
        self.assertEqual([str(m.groupe) for m in self.depute.groupes.all()], ["France-Testlandie"])
        # Un nom retiré par la source ne reste nulle part.
        self.assertEqual([c.prenom for c in Collaborateur.objects.all()], ["Nouveau"])
        self.assertFalse(GroupeParlementaire.objects.filter(identifiant_source="PO1").exists())

    def test_source_vide_ne_supprime_rien(self):
        self.assertEqual(_remplacer_groupes_et_collaborateurs({}, {}, {}), (0, 0))
        self.assertEqual(Collaborateur.objects.count(), 1)


class RemplacerCommissionsTests(TestCase):
    def test_etat_courant_remplace_l_ancien(self):
        depute = _elu("PA1")
        senateur = _elu("1S", chambre="SENAT")
        ancienne = Commission.objects.create(identifiant_source="PO1", chambre="AN", libelle="Lois")
        MembreCommission.objects.create(elu=depute, commission=ancienne, qualite="Membre")
        senat = Commission.objects.create(identifiant_source="SENAT:culture", chambre="SENAT", libelle="Culture")
        MembreCommission.objects.create(elu=senateur, commission=senat)

        cree = _remplacer_commissions(
            "AN",
            {"PO2": {"chambre": "AN", "libelle": "Finances", "libelle_abrege": "Finances"}},
            # Commission inconnue (PO9) et élu inconnu (PA9) ignorés.
            {"PA1": [("PO2", "Présidente", "2024-07-20"), ("PO9", "Membre", None)], "PA9": [("PO2", "", None)]},
        )

        self.assertEqual(cree, 1)
        self.assertEqual(
            list(depute.commissions.values_list("commission__libelle", "qualite")),
            [("Finances", "Présidente")],
        )
        # Les appartenances de l'autre chambre ne sont pas touchées.
        self.assertEqual(senateur.commissions.count(), 1)


class ImporterPhotosElusTests(TestCase):
    def test_copie_saute_l_invalide_et_retire_l_absente(self):
        avec_photo = _elu("PA1", url_photo_source=URL_AN.format(1))
        invalide = _elu("PA2", url_photo_source=URL_AN.format(2))
        disparue = _elu("PA3", url_photo_source=URL_AN.format(3))
        _elu("PA4")  # sans adresse : aucune requête
        PhotoElu.objects.create(
            elu=disparue, contenu=b"x", type_mime="image/jpeg", url_source="https://ailleurs.example/3.jpg", empreinte="x"
        )

        def telecharger(url, session=None):
            if url.endswith("/2.jpg"):
                raise photos.PhotoInvalide(url)
            if url.endswith("/3.jpg"):
                raise photos.PhotoAbsente(url)
            return b"jpeg", "image/jpeg"

        with mock.patch.object(photos, "telecharger_photo", side_effect=telecharger) as appel:
            resultat = importer_photos_elus.apply().get()

        self.assertEqual(appel.call_count, 3)
        self.assertEqual(
            (resultat["copiees"], resultat["invalides"], resultat["absentes"]), (1, 1, 1)
        )
        copie = PhotoElu.objects.get(elu=avec_photo)
        self.assertEqual((bytes(copie.contenu), copie.url_source), (b"jpeg", URL_AN.format(1)))
        self.assertFalse(PhotoElu.objects.filter(elu__in=[invalide, disparue]).exists())

    def test_copie_recente_pas_retelechargee(self):
        elu = _elu("PA1", url_photo_source=URL_AN.format(1))
        PhotoElu.objects.create(
            elu=elu, contenu=b"x", type_mime="image/jpeg", url_source=URL_AN.format(1), empreinte="x"
        )
        with mock.patch.object(photos, "telecharger_photo") as appel:
            importer_photos_elus.apply().get()
        appel.assert_not_called()


class ImporterLiensWikipediaTests(TestCase):
    def test_lien_pose_retire_et_chambre_vide_epargnee(self):
        depute = _elu("PA605782")
        ancien_lien = _elu("PA1", url_wikipedia="https://fr.wikipedia.org/wiki/Ancien")
        senateur = _elu("14263U", chambre="SENAT", url_wikipedia="https://fr.wikipedia.org/wiki/Gardé")
        reponses = {
            "P4123": {"605782": "https://fr.wikipedia.org/wiki/Laurent_Marcangeli"},
            "P1808": {},
            "P1186": {},
        }
        with mock.patch.object(wikidata, "articles_wikipedia", side_effect=reponses.get):
            importer_liens_wikipedia.apply().get()
        for elu in (depute, ancien_lien, senateur):
            elu.refresh_from_db()
        self.assertEqual(depute.url_wikipedia, "https://fr.wikipedia.org/wiki/Laurent_Marcangeli")
        # Plus relié par Wikidata : le lien est retiré.
        self.assertEqual(ancien_lien.url_wikipedia, "")
        # Réponse vide pour le Sénat : rien n'est effacé.
        self.assertEqual(senateur.url_wikipedia, "https://fr.wikipedia.org/wiki/Gardé")
