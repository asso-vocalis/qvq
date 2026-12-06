"""
Référencement : sitemap.xml, robots.txt et URL canonique. Le plan du site lit
la base (slugs de chaque modèle) : `TestCase` sur base réelle, lancé par
scripts/verifier.sh ou la CI (voir test_base_reelle.py).
"""
from datetime import date

from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from apps.elus.models import Elu
from apps.elus_territoriaux.models import EluTerritorial
from apps.partis.models import Parti
from apps.scrutins.models import Loi, Scrutin
from apps.site.context_processors import url_canonique

# Comme derrière Caddy : https transmis par l'en-tête X-Forwarded-Proto.
HTTPS = {"HTTP_X_FORWARDED_PROTO": "https"}


@override_settings(ALLOWED_HOSTS=["qvq.example"])
class ReferencementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.elu = Elu.objects.create(nom="Dupont", prenom="Anne", chambre="AN", identifiant_source="PA1")
        cls.parti = Parti.objects.create(nom="Parti A", sigle="PA")
        cls.loi = Loi.objects.create(titre="Loi climat", chambre="AN", identifiant_source="L1")
        cls.scrutin = Scrutin.objects.create(
            titre="l'ensemble du texte", chambre="AN", date_scrutin=date(2026, 1, 10), identifiant_source="S1"
        )
        cls.elu_territorial = EluTerritorial.objects.create(
            echelon="MUNICIPAL", nom="Martin", prenom="Paul", identifiant_source="RNE-1",
            derniere_vue_le=timezone.now(),
        )

    def _get(self, url):
        return self.client.get(url, HTTP_HOST="qvq.example", **HTTPS)

    def test_index_liste_chaque_section_en_https(self):
        contenu = self._get("/sitemap.xml").content.decode()
        for section in ("pages", "elus", "partis", "lois", "scrutins", "elus-territoriaux"):
            self.assertIn(f"<loc>https://qvq.example/sitemap-{section}.xml</loc>", contenu)

    def test_chaque_fiche_est_dans_sa_section(self):
        attendus = {
            "elus": f"/elus/{self.elu.slug}/",
            "partis": f"/partis/{self.parti.slug}/",
            "lois": f"/lois/{self.loi.slug}/",
            "scrutins": f"/scrutins/{self.scrutin.slug}/",
            "elus-territoriaux": f"/elus-territoriaux/{self.elu_territorial.slug}/",
        }
        for section, chemin in attendus.items():
            with self.subTest(section=section):
                reponse = self._get(f"/sitemap-{section}.xml")
                self.assertEqual(reponse.status_code, 200)
                self.assertIn(f"<loc>https://qvq.example{chemin}</loc>", reponse.content.decode())
                # La fiche listée existe bel et bien.
                self.assertEqual(self._get(chemin).status_code, 200)

    def test_robots_pointe_vers_le_plan_et_ecarte_admin_api_et_fragments(self):
        reponse = self._get("/robots.txt")
        self.assertEqual(reponse["Content-Type"], "text/plain; charset=utf-8")
        lignes = reponse.content.decode().splitlines()
        for ligne in ("Disallow: /admin/", "Disallow: /api/", "Disallow: /circonscriptions/point/",
                      "Sitemap: https://qvq.example/sitemap.xml"):
            self.assertIn(ligne, lignes)
        # La page de recherche elle-même reste indexable.
        self.assertNotIn("Disallow: /circonscriptions/", lignes)

    def test_canonique_dans_la_page_sans_les_filtres(self):
        self.assertContains(
            self._get("/lois/?q=climat&chambre=AN"), '<link rel="canonical" href="https://qvq.example/lois/">'
        )

    def test_canonique_garde_la_page_au_dela_de_la_premiere(self):
        cas = {
            "/lois/?page=1": "https://qvq.example/lois/",
            "/lois/?page=3&q=climat": "https://qvq.example/lois/?page=3",
            "/lois/?page=²": "https://qvq.example/lois/",
            "/lois/?page=abc": "https://qvq.example/lois/",
        }
        for url, canonique in cas.items():
            with self.subTest(url=url):
                requete = RequestFactory().get(url, HTTP_HOST="qvq.example", **HTTPS)
                self.assertEqual(url_canonique(requete)["url_canonique"], canonique)
