"""
Filtres et limitation de débit de l'API (config/api.py), sur base réelle.
"""
from datetime import date
from unittest import mock

from django.core.cache import caches
from django.test import TestCase
from redis.exceptions import ConnectionError as RedisConnectionError

from apps.elus.models import Elu
from apps.scrutins.models import Scrutin
from apps.votes.models import Vote
from config.api import LimitationParIP


class FiltresApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.anne = Elu.objects.create(nom="Dupont", prenom="Anne", chambre="AN", identifiant_source="PA1",
                                      mandat_en_cours=True)
        cls.paul = Elu.objects.create(nom="Martin", prenom="Paul", chambre="SENAT", identifiant_source="S1",
                                      mandat_en_cours=False)
        cls.s1, cls.s2 = (
            Scrutin.objects.create(titre=f"Scrutin {n}", chambre="AN", date_scrutin=date(2026, 1, n),
                                   identifiant_source=f"V{n}")
            for n in (1, 2)
        )
        for elu in (cls.anne, cls.paul):
            for scrutin in (cls.s1, cls.s2):
                Vote.objects.create(elu=elu, scrutin=scrutin, position="POUR")

    def _ids(self, url):
        reponse = self.client.get(url)
        self.assertEqual(reponse.status_code, 200)
        return sorted(ligne["id"] for ligne in reponse.json()["results"])

    def test_votes_par_elu_et_par_scrutin(self):
        votes_anne = sorted(Vote.objects.filter(elu=self.anne).values_list("id", flat=True))
        self.assertEqual(self._ids(f"/api/votes/?elu={self.anne.id}"), votes_anne)
        self.assertEqual(len(self._ids(f"/api/votes/?elu={self.anne.id}&scrutin={self.s2.id}")), 1)

    def test_filtres_texte_et_booleen(self):
        self.assertEqual(self._ids("/api/elus/?chambre=SENAT"), [self.paul.id])
        self.assertEqual(self._ids("/api/elus/?mandat_en_cours=true"), [self.anne.id])

    def test_valeur_mal_formee_refusee(self):
        for url in ("/api/votes/?elu=abc", "/api/elus/?mandat_en_cours=peut-etre"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 400)

    def test_filtres_documentes_dans_le_schema(self):
        schema = self.client.get("/api/schema/", {"format": "json"}).json()
        parametres = {p["name"] for p in schema["paths"]["/api/votes/"]["get"]["parameters"]}
        self.assertTrue({"elu", "scrutin", "cursor", "page_size"} <= parametres)


@mock.patch.object(LimitationParIP, "THROTTLE_RATES", {"anon": "2/min"})
class LimitationDebitTests(TestCase):
    def setUp(self):
        caches["limitation"].clear()

    def _statut(self, ip_client):
        # Comme derrière Caddy : REMOTE_ADDR est Caddy, le client est en
        # dernier dans X-Forwarded-For.
        return self.client.get("/api/partis/", REMOTE_ADDR="172.18.0.9",
                               HTTP_X_FORWARDED_FOR=ip_client).status_code

    def test_au_dela_du_taux_429_par_client_et_non_pour_tous(self):
        self.assertEqual([self._statut("203.0.113.1") for _ in range(3)], [200, 200, 429])
        # Autre client derrière le même Caddy : son propre compteur.
        self.assertEqual(self._statut("203.0.113.2"), 200)

    def test_redis_indisponible_la_requete_passe(self):
        with mock.patch.object(LimitationParIP.cache, "get", side_effect=RedisConnectionError("refusé")), \
                self.assertLogs("config.api", "WARNING"):
            self.assertEqual(self._statut("203.0.113.3"), 200)
