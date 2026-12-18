"""
Mentions légales et engagements de la page « Données personnelles » qui
dépendent du code : pas de cookie, pas de ressource tierce dans la doc d'API.
"""
from django.test import SimpleTestCase


class MentionsLegalesTests(SimpleTestCase):
    def test_page_presente_editeur_sources_et_donnees_personnelles(self):
        reponse = self.client.get("/mentions-legales/")
        self.assertEqual(reponse.status_code, 200)
        for ancre in ("editeur", "sources", "donnees-personnelles", "cookies", "droits"):
            self.assertContains(reponse, f'id="{ancre}"')
        self.assertContains(reponse, "Licence Ouverte")
        self.assertContains(reponse, "cnil.fr")

    def test_pied_de_page_renvoie_aux_mentions(self):
        reponse = self.client.get("/mentions-legales/")
        self.assertContains(reponse, 'href="/mentions-legales/#sources"')
        self.assertContains(reponse, 'href="/mentions-legales/#donnees-personnelles"')

    def test_aucun_cookie_depose(self):
        # La page affirme que le site public ne dépose aucun cookie.
        self.assertEqual(self.client.get("/mentions-legales/").cookies, {})

    def test_doc_api_sans_ressource_tierce(self):
        for url in ("/api/docs/", "/api/redoc/"):
            with self.subTest(url=url):
                contenu = self.client.get(url).content.decode()
                for hote in ("jsdelivr", "googleapis", "gstatic", "unpkg"):
                    self.assertNotIn(hote, contenu)
