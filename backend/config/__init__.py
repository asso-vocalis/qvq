# Importer l'app Celery ici garantit qu'elle est chargée dès le démarrage de Django,
# afin que le décorateur @shared_task (utilisé dans les tasks.py de chaque app) trouve
# toujours une instance d'app Celery configurée, y compris en dehors d'un worker
# (ex: appel direct depuis une vue ou le shell Django).
from .celery import app as celery_app

__all__ = ("celery_app",)
