"""
Alerte par e-mail quand une tâche Celery échoue définitivement.

Avant, un import en échec ne se voyait qu'en allant consulter
/admin/django_celery_results/ : un dump Sénat vide ou une tâche tuée pouvaient
passer des jours inaperçus. Branché sur le signal `task_failure`
(config/celery.py), qui ne part qu'à l'échec final : les nouvelles tentatives
programmées par `self.retry` n'alertent pas, et un dépassement de la limite
de durée douce (SoftTimeLimitExceeded) si. La limite dure, elle, tue le
processus sans signal : c'est une raison de plus pour que la douce passe en
premier (voir CELERY_TASK_SOFT_TIME_LIMIT).

Désactivée tant que ALERTES_EMAIL est vide (dev, tests, serveur pas encore
configuré). Un SMTP en panne ne doit pas masquer l'échec d'origine : l'erreur
d'envoi est journalisée, jamais propagée.
"""
import logging
import traceback

from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)


def alerter_echec(sender=None, task_id=None, exception=None, args=None, kwargs=None, einfo=None, **_):
    destinataires = settings.ALERTES_EMAIL
    if not destinataires:
        return
    nom = getattr(sender, "name", "tâche inconnue")
    trace = str(einfo) if einfo else "".join(traceback.format_exception(exception))
    corps = (
        f"La tâche {nom} a échoué.\n\n"
        f"Erreur : {exception!r}\n"
        f"Arguments : {args or []} {kwargs or {}}\n"
        f"Identifiant : {task_id}\n"
        f"Historique : /admin/django_celery_results/taskresult/?task_id={task_id}\n\n"
        # La fin suffit : c'est là qu'est l'erreur, et un import peut produire
        # un traceback très long.
        f"Traceback (fin) :\n{trace[-4000:]}"
    )
    try:
        send_mail(f"[Qui Vote Quoi] Échec : {nom.rsplit('.', 1)[-1]}", corps, None, destinataires)
    except Exception:
        logger.exception("Alerte d'échec de %s non envoyée", nom)
