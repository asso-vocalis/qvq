"""
Cache applicatif (Redis, base 1 — voir CACHES dans settings.py) : quelques
agrégats coûteux et identiques pour tous les visiteurs, qui ne changent qu'au
fil des imports (compteurs de l'accueil, taux d'absence moyen de l'AN).
Volontairement pas de cache de pages entières : les vues renvoient tantôt la
page, tantôt un fragment htmx selon l'en-tête HX-Request, et une page en
cache devrait être invalidée à chaque import de n'importe quelle donnée
qu'elle affiche.

Invalidation : `vider_apres_tache` vide tout ce cache dès qu'une tâche Celery
du projet se termine, en succès ou en échec (voir config/celery.py) — les
valeurs en cache ne peuvent
changer qu'à ce moment-là ; DUREE_CACHE_SECONDES n'est qu'un filet si ce
signal manquait (tâche lancée hors Celery, worker arrêté en cours de route).
"""
import logging

from django.core.cache import cache
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

DUREE_CACHE_SECONDES = 24 * 3600


def memoiser(cle, calcul, duree=DUREE_CACHE_SECONDES):
    """
    Valeur en cache pour `cle`, sinon `calcul()` (mis en cache pour `duree`
    secondes). Redis indisponible : on calcule directement plutôt que de
    renvoyer une erreur 500 — le cache accélère le site, il ne doit jamais
    pouvoir le casser. Une valeur None n'est pas mise en cache (indiscernable
    d'une absence de clé pour Django), elle est recalculée à chaque appel.
    """
    try:
        valeur = cache.get(cle)
    except RedisError as exc:
        logger.warning("cache indisponible (%s), calcul direct de %s", exc, cle)
        return calcul()
    if valeur is None:
        valeur = calcul()
        try:
            cache.set(cle, valeur, duree)
        except RedisError as exc:
            logger.warning("cache indisponible (%s), %s non mis en cache", exc, cle)
    return valeur


def vider_apres_tache(sender=None, **kwargs):
    """
    Récepteur du signal Celery `task_postrun` (branché dans config/celery.py) :
    vide le cache après toute tâche du projet (`apps.*` : imports, recalculs),
    seules à modifier les données mises en cache — qu'elle ait réussi ou non,
    car une tâche en échec a pu écrire en base avant d'échouer. `cache.clear()` ne vide que
    la base Redis du cache (FLUSHDB), jamais celle du broker — voir la garde
    sur CACHES dans settings.py.
    """
    if not getattr(sender, "name", "").startswith("apps."):
        return
    try:
        cache.clear()
    except RedisError as exc:
        logger.warning("cache indisponible (%s), non vidé après %s", exc, sender.name)
