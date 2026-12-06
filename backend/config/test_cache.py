from types import SimpleNamespace
from unittest import mock

from celery.signals import task_postrun
from django.core.cache import cache
from django.test import SimpleTestCase
from redis.exceptions import ConnectionError as RedisConnectionError

from config.cache import memoiser, vider_apres_tache


class MemoiserTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_calcule_une_seule_fois(self):
        calcul = mock.Mock(return_value=42)
        self.assertEqual(memoiser("cle", calcul), 42)
        self.assertEqual(memoiser("cle", calcul), 42)
        calcul.assert_called_once()

    def test_none_n_est_pas_mis_en_cache(self):
        calcul = mock.Mock(return_value=None)
        memoiser("cle", calcul)
        memoiser("cle", calcul)
        self.assertEqual(calcul.call_count, 2)

    def test_redis_indisponible_calcule_directement(self):
        with mock.patch("config.cache.cache") as cache_en_panne:
            cache_en_panne.get.side_effect = RedisConnectionError("refusé")
            self.assertEqual(memoiser("cle", lambda: 7), 7)


class ViderApresTacheTests(SimpleTestCase):
    def setUp(self):
        cache.set("cle", 1)

    def test_tache_du_projet_vide_le_cache(self):
        vider_apres_tache(sender=SimpleNamespace(name="apps.votes.tasks.importer_votes_depuis_source"))
        self.assertIsNone(cache.get("cle"))

    def test_tache_en_echec_vide_aussi_le_cache(self):
        # Le récepteur réel, via le signal : une tâche en échec a pu écrire en
        # base avant de lever (import Sénat en mode dégradé).
        tache = mock.Mock()  # hashable, contrairement à SimpleNamespace
        tache.name = "apps.elus.tasks.importer_elus_depuis_senat"
        task_postrun.send(
            sender=tache,
            task_id="test",
            state="FAILURE",
        )
        self.assertIsNone(cache.get("cle"))

    def test_tache_externe_ne_vide_pas(self):
        vider_apres_tache(sender=SimpleNamespace(name="celery.backend_cleanup"))
        self.assertEqual(cache.get("cle"), 1)
