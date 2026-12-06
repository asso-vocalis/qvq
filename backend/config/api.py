"""
Filtres et limitation de débit communs à toute l'API publique (voir
REST_FRAMEWORK dans settings.py).

Filtres : chaque vue déclare les siens dans `filtres`, un dict
`{paramètre: (champ, type)}`. Sans filtre, retrouver les votes d'un élu
imposait de parcourir toute la table, page par page. Écrits ici plutôt
qu'avec django-filter : une poignée d'égalités simples ne justifie pas une
dépendance de plus. drf-spectacular lit get_schema_operation_parameters,
donc chaque filtre apparaît dans /api/docs/ sans annotation par vue.

Limitation de débit : trois workers gunicorn synchrones servent le site et
l'API ; quelques clients qui aspirent l'API sans pause suffisaient à
ralentir tout le site.
"""
import logging

from django.core.cache import caches
from redis.exceptions import RedisError
from rest_framework.exceptions import ValidationError
from rest_framework.filters import BaseFilterBackend
from rest_framework.throttling import AnonRateThrottle

logger = logging.getLogger(__name__)

TYPES_OPENAPI = {int: "integer", str: "string", bool: "boolean"}


def _convertir(parametre, valeur, type_attendu):
    if type_attendu is bool:
        if valeur.lower() in ("true", "1"):
            return True
        if valeur.lower() in ("false", "0"):
            return False
        raise ValidationError({parametre: "true ou false attendu."})
    if type_attendu is int:
        if not valeur.isascii() or not valeur.isdigit():
            raise ValidationError({parametre: "Identifiant numérique attendu."})
        return int(valeur)
    return valeur


class FiltreParChamps(BaseFilterBackend):
    """
    Égalité stricte sur les champs déclarés par la vue (`filtres`). Une valeur
    mal formée renvoie une erreur 400 plutôt qu'une liste vide ou complète :
    un client qui se trompe de format doit le savoir.
    """

    def filter_queryset(self, request, queryset, view):
        for parametre, (champ, type_attendu) in getattr(view, "filtres", {}).items():
            valeur = request.query_params.get(parametre)
            if valeur not in (None, ""):
                queryset = queryset.filter(**{champ: _convertir(parametre, valeur, type_attendu)})
        return queryset

    def get_schema_operation_parameters(self, view):
        return [
            {
                "name": parametre,
                "required": False,
                "in": "query",
                "description": f"Filtre sur {champ}",
                "schema": {"type": TYPES_OPENAPI[type_attendu]},
            }
            for parametre, (champ, type_attendu) in getattr(view, "filtres", {}).items()
        ]


class LimitationParIP(AnonRateThrottle):
    """
    Limite par adresse IP (taux : DEFAULT_THROTTLE_RATES["anon"]). Compteurs
    dans une base Redis dédiée (cache « limitation ») : le cache par défaut
    est vidé après chaque tâche Celery, ce qui remettrait les compteurs à
    zéro. Redis indisponible : la requête passe, comme pour le cache
    applicatif (config/cache.py) — la limitation protège le site, elle ne
    doit jamais pouvoir le casser.
    """

    cache = caches["limitation"]

    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except RedisError as exc:
            logger.warning("limitation de débit indisponible (%s), requête acceptée", exc)
            return True
