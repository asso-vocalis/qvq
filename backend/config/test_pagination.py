"""
Pagination par curseur de l'API (config/pagination.py), contre une vraie base :
le curseur se traduit en `WHERE id > ... ORDER BY id`, que seul PostgreSQL
exécute vraiment. Lancés par scripts/verifier.sh ou la CI (voir
apps/site/test_base_reelle.py).
"""
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.partis.models import Parti


def _parti(numero):
    return Parti.objects.create(nom=f"Parti {numero}", sigle=f"P{numero}")


class PaginationParCurseurTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        # Noms en ordre inverse des id : prouve que l'API trie sur l'id, pas
        # sur le `Meta.ordering = ["nom"]` du modèle.
        cls.partis = [_parti(numero) for numero in (5, 4, 3, 2, 1)]

    def _parcourir(self, url, pendant=None):
        """Suit les liens `next` ; `pendant(page)` est appelé après chaque page."""
        ids, pages = [], 0
        while url:
            reponse = self.client.get(url)
            self.assertEqual(reponse.status_code, 200)
            ids += [parti["id"] for parti in reponse.json()["results"]]
            url = reponse.json()["next"]
            pages += 1
            if pendant:
                pendant(pages)
        return ids

    def test_parcours_complet_dans_l_ordre_des_id_sans_doublon(self):
        ids = self._parcourir("/api/partis/?page_size=2")
        self.assertEqual(ids, sorted(parti.id for parti in self.partis))

    def test_ligne_ajoutee_pendant_le_parcours_arrive_a_la_fin(self):
        # Un import qui tourne pendant qu'un client parcourt l'API : rien de
        # sauté ni de répété, la nouvelle ligne arrive en dernier.
        nouveaux = []

        def ajouter_apres_la_premiere_page(page):
            if page == 1:
                nouveaux.append(_parti(6))

        ids = self._parcourir("/api/partis/?page_size=2", pendant=ajouter_apres_la_premiere_page)
        self.assertEqual(ids, sorted(parti.id for parti in self.partis) + [nouveaux[0].id])

    def test_pas_de_count_ni_de_numero_de_page(self):
        with CaptureQueriesContext(connection) as requetes:
            reponse = self.client.get("/api/partis/")
        self.assertNotIn("count", reponse.json())
        self.assertFalse([q for q in requetes if "COUNT(" in q["sql"].upper()])

    def test_taille_de_page_plafonnee(self):
        for numero in range(6, 507):
            _parti(numero)
        reponse = self.client.get("/api/partis/?page_size=10000")
        self.assertEqual(len(reponse.json()["results"]), 500)

    def test_schema_openapi_decrit_le_curseur(self):
        reponse = self.client.get("/api/schema/", {"format": "json"})
        self.assertEqual(reponse.status_code, 200)
        parametres = {p["name"] for p in reponse.json()["paths"]["/api/partis/"]["get"]["parameters"]}
        self.assertTrue({"cursor", "page_size"} <= parametres)
