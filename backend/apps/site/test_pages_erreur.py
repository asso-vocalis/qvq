"""Pages d'erreur 404 et 500 (rendues par Django quand DEBUG=False, comme en test)."""
from django.template.loader import render_to_string
from django.test import SimpleTestCase


class PagesErreurTests(SimpleTestCase):
    def test_404_garde_le_menu_et_propose_des_pistes(self):
        reponse = self.client.get("/cette-page-n-existe-pas/")
        self.assertEqual(reponse.status_code, 404)
        self.assertContains(reponse, "Page introuvable", status_code=404)
        self.assertContains(reponse, 'class="rubriques"', status_code=404)

    def test_500_se_rend_sans_contexte_ni_requete(self):
        # Django rend 500.html sans contexte : le gabarit ne doit dépendre de rien d'autre.
        html = render_to_string("500.html")
        self.assertIn("Erreur du serveur", html)
        self.assertIn('href="/"', html)
