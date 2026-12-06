"""
Classe de base de toutes les tâches Celery du projet (voir config/celery.py,
`task_cls`) et limites de durée des imports historiques.

Exécution exclusive : deux exécutions simultanées d'un même import (lancement
manuel pendant l'exécution planifiée, nouvelle tentative qui rattrape une
exécution encore en cours) écriraient les mêmes lignes en parallèle et
doubleraient la charge sur la source. Chaque tâche prend donc un verrou
consultatif PostgreSQL à son nom ; si une autre exécution le tient déjà, elle
s'arrête aussitôt, sans échec, avec un avertissement dans le journal.

Pourquoi PostgreSQL plutôt que Redis : le cache Redis est vidé après chaque
tâche (config/cache.py), ce qui effacerait un verrou posé là ; et un verrou
consultatif de session disparaît de lui-même avec la connexion si le
processus meurt (limite de durée dépassée, worker relancé), sans délai
d'expiration à deviner.
"""
import logging
import zlib

from celery import Task
from django.db import connection

logger = logging.getLogger(__name__)

# Imports manuels des législatures et sessions antérieures : des archives
# entières, bien plus longues que l'import quotidien. La limite globale
# (CELERY_TASK_SOFT_TIME_LIMIT, settings.py) les couperait.
DUREE_IMPORT_HISTORIQUE = {"soft_time_limit": 12 * 3600, "time_limit": 12 * 3600 + 600}


def cle_verrou(nom_tache):
    """Clé du verrou consultatif : un entier stable dérivé du nom de la tâche."""
    return zlib.crc32(nom_tache.encode())


class TacheExclusive(Task):
    def __call__(self, *args, **kwargs):
        cle = cle_verrou(self.name)
        with connection.cursor() as curseur:
            curseur.execute("SELECT pg_try_advisory_lock(%s)", [cle])
            obtenu = curseur.fetchone()[0]
        if not obtenu:
            logger.warning("%s : déjà en cours d'exécution, celle-ci est abandonnée", self.name)
            return {"status": "ignore", "raison": "déjà en cours"}
        try:
            return super().__call__(*args, **kwargs)
        finally:
            with connection.cursor() as curseur:
                curseur.execute("SELECT pg_advisory_unlock(%s)", [cle])
