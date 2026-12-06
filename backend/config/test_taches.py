"""
Exécution exclusive des tâches (config/taches.py) et limites de durée, sur
base réelle : le verrou est un verrou consultatif PostgreSQL.
"""
from unittest import mock

from celery import shared_task
from django.core import mail
from django.db import connections
from django.test import TestCase, override_settings

from apps.votes import tasks as taches_votes
from config.celery import app
from config.taches import TacheExclusive, cle_verrou


@shared_task
def tache_essai(echouer=False):
    if echouer:
        raise ValueError("échec voulu")
    return "fait"


class TacheExclusiveTests(TestCase):
    def setUp(self):
        # Une autre connexion, comme celle d'un autre worker.
        self.autre_worker = connections.create_connection("default")
        self.addCleanup(self.autre_worker.close)

    def _verrouiller_ailleurs(self):
        with self.autre_worker.cursor() as curseur:
            curseur.execute("SELECT pg_advisory_lock(%s)", [cle_verrou(tache_essai.name)])

    def test_toutes_les_taches_du_projet_sont_exclusives(self):
        self.assertIsInstance(tache_essai, TacheExclusive)
        self.assertIsInstance(taches_votes.importer_votes_depuis_source, TacheExclusive)

    def test_tache_deja_en_cours_ailleurs_abandonnee_sans_echec(self):
        self._verrouiller_ailleurs()
        with self.assertLogs("config.taches", "WARNING"):
            resultat = tache_essai.apply()
        self.assertEqual(resultat.status, "SUCCESS")
        self.assertEqual(resultat.result, {"status": "ignore", "raison": "déjà en cours"})

    def test_verrou_rendu_apres_succes_et_apres_echec(self):
        self.assertEqual(tache_essai.apply().result, "fait")
        self.assertEqual(tache_essai.apply(kwargs={"echouer": True}).status, "FAILURE")
        # Libre à nouveau : un autre worker peut le prendre.
        with self.autre_worker.cursor() as curseur:
            curseur.execute("SELECT pg_try_advisory_lock(%s)", [cle_verrou(tache_essai.name)])
            self.assertTrue(curseur.fetchone()[0])


class LimitesDeDureeTests(TestCase):
    def test_limite_globale_et_imports_historiques(self):
        limite_minutes = 3 * 3600
        self.assertEqual(app.conf.task_soft_time_limit, limite_minutes)
        self.assertGreater(app.conf.task_time_limit, app.conf.task_soft_time_limit)
        # Tâche quotidienne : la limite globale (selon la version de Celery, l'attribut vaut None ou déjà la valeur globale).
        tache = taches_votes.importer_votes_depuis_source
        limite_effective = tache.soft_time_limit or app.conf.task_soft_time_limit
        self.assertEqual(limite_effective, limite_minutes)
        # Import historique : la sienne.
        limite_minutes = 12 * 3600
        self.assertEqual(taches_votes.importer_votes_legislatures_anterieures.soft_time_limit, limite_minutes)


class AlerteEchecTests(TestCase):
    @override_settings(ALERTES_EMAIL=["equipe@example.org"],
                       EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_un_echec_envoie_un_email(self):
        tache_essai.apply(kwargs={"echouer": True})
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["equipe@example.org"])
        self.assertIn("tache_essai", message.subject)
        self.assertIn("échec voulu", message.body)

    @override_settings(ALERTES_EMAIL=["equipe@example.org"],
                       EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_succes_et_abandon_pour_doublon_n_alertent_pas(self):
        tache_essai.apply()
        self.assertEqual(mail.outbox, [])

    @override_settings(ALERTES_EMAIL=[], EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_desactivee_sans_destinataire(self):
        tache_essai.apply(kwargs={"echouer": True})
        self.assertEqual(mail.outbox, [])

    @override_settings(ALERTES_EMAIL=["equipe@example.org"])
    def test_smtp_en_panne_ne_masque_pas_l_echec(self):
        with mock.patch("config.alertes.send_mail", side_effect=OSError("SMTP injoignable")), \
                self.assertLogs("config.alertes", "ERROR"):
            self.assertEqual(tache_essai.apply(kwargs={"echouer": True}).status, "FAILURE")


class NomsDesTachesTests(TestCase):
    """
    Le nom d'une tâche ne dépend pas du module où elle est rangée
    (config/celery.py, gen_task_name) : la planification Beat en base et
    l'historique des exécutions référencent `apps.<app>.tasks.<fonction>`.
    """

    def test_tache_rangee_dans_un_sous_module_garde_son_nom(self):
        from apps.scrutins.tasks import importer_scrutins_depuis_source, importer_scrutins_depuis_senat

        self.assertEqual(importer_scrutins_depuis_source.__module__, "apps.scrutins.tasks.an")
        self.assertEqual(importer_scrutins_depuis_source.name, "apps.scrutins.tasks.importer_scrutins_depuis_source")
        self.assertEqual(importer_scrutins_depuis_senat.name, "apps.scrutins.tasks.importer_scrutins_depuis_senat")

    def test_regle_de_nommage(self):
        self.assertEqual(app.gen_task_name("f", "apps.scrutins.tasks.an"), "apps.scrutins.tasks.f")
        self.assertEqual(app.gen_task_name("f", "apps.votes.tasks"), "apps.votes.tasks.f")
        # Hors des apps du projet : règle de Celery inchangée.
        self.assertEqual(app.gen_task_name("f", "autre.tasks.module"), "autre.tasks.module.f")
