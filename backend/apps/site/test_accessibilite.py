"""Déclaration d'accessibilité, plan du site et mention de conformité du pied de page."""
from django.test import SimpleTestCase
from django.urls import reverse

from .sitemaps import PagesPrincipalesSitemap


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


class PlanDuSiteTests(SimpleTestCase):
    def test_plan_reprend_chaque_page_principale(self):
        reponse = self.client.get("/plan-du-site/")
        for nom in PagesPrincipalesSitemap().items():
            self.assertContains(reponse, f'href="{reverse(nom)}"')

    def test_pied_de_page_et_menu_en_listes(self):
        reponse = self.client.get("/comprendre/")
        self.assertContains(reponse, '<li><a href="/plan-du-site/">Plan du site</a></li>')
        self.assertContains(reponse, '<li><a href="/lois/">Lois</a></li>')
