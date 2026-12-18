"""Déclaration d'accessibilité et mention de conformité du pied de page."""
from django.test import SimpleTestCase


class DeclarationAccessibiliteTests(SimpleTestCase):
    def test_declaration_suit_le_modele_rgaa(self):
        reponse = self.client.get("/accessibilite/")
        self.assertEqual(reponse.status_code, 200)
        for ancre in ("etat", "resultats", "non-accessibles", "etablissement", "contact", "recours"):
            self.assertContains(reponse, f'id="{ancre}"')
        self.assertContains(reponse, "partiellement conforme")
        self.assertContains(reponse, "Défenseur des droits")

    def test_mention_de_conformite_sur_chaque_page(self):
        reponse = self.client.get("/mentions-legales/")
        self.assertContains(reponse, '<a href="/accessibilite/">Accessibilité : partiellement conforme</a>')
