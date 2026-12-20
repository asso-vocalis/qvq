"""
État des données en bas de page : regroupement par source (fonction pure) et
dernier résultat de chaque tâche, lu sur base réelle (DISTINCT ON).
"""
from datetime import datetime, timedelta, timezone as tz
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase
from django_celery_beat.models import CrontabSchedule, PeriodicTask
from django_celery_results.models import TaskResult

from apps.site.views.etat_donnees import AUTRES, regrouper_par_source

T0 = datetime(2026, 12, 18, 3, 0, tzinfo=tz.utc)


def resultat(statut, heures=0):
    return SimpleNamespace(status=statut, date_done=T0 + timedelta(hours=heures))


class RegrouperParSourceTests(SimpleTestCase):
    def test_source_prend_l_etat_le_plus_grave_et_la_derniere_reussite(self):
        etat = regrouper_par_source(
            [
                ("Import des élus (AN)", "a", None),
                ("Import des votes (AN)", "b", None),
                ("Import des élus (Sénat)", "c", None),
            ],
            {"a": resultat("SUCCESS", 1), "b": resultat("FAILURE", 2), "c": resultat("SUCCESS", 3)},
        )
        an, senat = etat["sources"]
        self.assertEqual((an["nom"], an["etat"], an["derniere_maj"]), ("Assemblée nationale", "echec", T0 + timedelta(hours=1)))
        self.assertEqual((senat["nom"], senat["etat"]), ("Sénat", "ok"))
        self.assertEqual(etat["nb_echecs"], 1)
        self.assertEqual(etat["derniere_maj"], T0 + timedelta(hours=3))

    def test_sans_resultat_jamais_ou_resultat_expire(self):
        etat = regrouper_par_source(
            [("Import mensuel (communes, RNE)", "a", T0), ("Recalcul de la carte", "b", None)], {}
        )
        rne, autres = etat["sources"]
        self.assertEqual(rne["taches"][0]["libelle"], "Résultat non conservé")
        self.assertEqual(rne["taches"][0]["date"], T0)
        self.assertEqual((autres["nom"], autres["taches"][0]["libelle"]), (AUTRES, "Pas encore exécuté"))
        self.assertIsNone(etat["derniere_maj"])
        self.assertEqual(etat["nb_echecs"], 0)


class EtatDonneesVueTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        horaire = CrontabSchedule.objects.create(minute="0", hour="3")
        PeriodicTask.objects.create(name="Import des votes (AN)", task="apps.votes.t", crontab=horaire)
        PeriodicTask.objects.create(name="Nettoyage", task="celery.backend_cleanup", crontab=horaire)
        for i, statut in enumerate(["SUCCESS", "FAILURE"]):
            TaskResult.objects.create(task_id=f"id{i}", task_name="apps.votes.t", status=statut)
        # date_done est en auto_now : on la fixe après coup pour ordonner.
        TaskResult.objects.filter(task_id="id0").update(date_done=T0)
        TaskResult.objects.filter(task_id="id1").update(date_done=T0 + timedelta(hours=1))

    def test_fragment_resume_en_une_ligne(self):
        reponse = self.client.get("/etat-des-donnees/", HTTP_HX_REQUEST="true")
        self.assertContains(reponse, "1 traitement en échec")
        self.assertContains(reponse, '<a href="/etat-des-donnees/">Détail par source</a>')
        self.assertNotContains(reponse, "Assemblée nationale")
        self.assertNotContains(reponse, "<html")

    def test_page_entiere_detaille_les_sources_sans_les_taches_celery(self):
        reponse = self.client.get("/etat-des-donnees/")
        self.assertContains(reponse, "<html")
        self.assertNotContains(reponse, 'data-hx-get="/etat-des-donnees/"')
        self.assertContains(reponse, "<h1>État des données</h1>")
        self.assertContains(reponse, "Assemblée nationale")
        self.assertNotContains(reponse, "Nettoyage")
        self.assertNotContains(reponse, "Détail par source")

    def test_chaque_page_charge_le_bloc(self):
        reponse = self.client.get("/mentions-legales/")
        self.assertContains(reponse, 'data-hx-get="/etat-des-donnees/"')
        self.assertContains(reponse, 'href="/etat-des-donnees/"')
