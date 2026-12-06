"""Point d'entrée de l'application Celery, partagé par les conteneurs `worker` et `beat`."""
import os

from celery import Celery
from celery.signals import task_failure, task_postrun

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# Toutes les tâches héritent de TacheExclusive : une même tâche ne tourne
# jamais deux fois en même temps (voir config/taches.py).
class CeleryQvq(Celery):
    def gen_task_name(self, name, module):
        # Un module de tâches devenu paquet (apps/<app>/tasks/<thème>.py)
        # garde le nom de tâche `apps.<app>.tasks.<fonction>` : c'est ce nom
        # que référencent la planification Celery Beat en base (migrations
        # de planification) et l'historique django_celery_results. Le
        # découpage d'un fichier ne doit jamais changer le nom d'une tâche.
        avant, separateur, _ = module.partition(".tasks.")
        if module.startswith("apps.") and separateur:
            module = f"{avant}.tasks"
        return super().gen_task_name(name, module)


app = CeleryQvq("qvq", task_cls="config.taches:TacheExclusive")

# Toutes les clés `CELERY_*` de settings.py alimentent la config Celery (namespace
# "CELERY") : un seul fichier de configuration à maintenir plutôt que deux.
app.config_from_object("django.conf:settings", namespace="CELERY")

# Découvre automatiquement le module `tasks.py` de chaque app listée dans
# INSTALLED_APPS (apps.elus, apps.partis, apps.scrutins, apps.votes) : pas besoin
# d'enregistrer les tâches une par une ici.
app.autodiscover_tasks()


# task_postrun plutôt que task_success : une tâche qui échoue a pu écrire en
# base avant d'échouer (import Sénat en mode dégradé, voir DumpSenatVide).
@task_postrun.connect
def _vider_cache(sender=None, **kwargs):
    # Import différé : ce module est chargé avant que Django ne soit prêt.
    from config.cache import vider_apres_tache

    vider_apres_tache(sender=sender, **kwargs)


# Alerte par e-mail à l'échec définitif d'une tâche : voir config/alertes.py.
@task_failure.connect
def _alerter(**kwargs):
    from config.alertes import alerter_echec

    alerter_echec(**kwargs)
