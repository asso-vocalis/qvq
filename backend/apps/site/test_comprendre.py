"""Page « Comprendre le site » et schéma de lecture, partagé avec l'accueil."""
from django.template.loader import render_to_string
from django.test import SimpleTestCase


class ComprendreTests(SimpleTestCase):
    def test_page_presente_schema_neutralite_tris_et_calculs(self):
        reponse = self.client.get("/comprendre/")
        self.assertEqual(reponse.status_code, 200)
        for ancre in ("lire", "transparence", "neutralite", "presentation", "calculs", "limites"):
            self.assertContains(reponse, f'id="{ancre}"')
        self.assertContains(reponse, 'class="schema-chaine"', count=2)

    def test_schema_lie_chaque_etape_a_sa_liste(self):
        html = render_to_string("site/_schema_lecture.html")
        for url in ("/lois/", "/scrutins/", "/elus/", "/partis/", "/etat-des-donnees/"):
            self.assertIn(f'href="{url}"', html)

    def test_navigation_mene_a_la_page(self):
        self.assertContains(self.client.get("/mentions-legales/"), 'href="/comprendre/"', count=2)
