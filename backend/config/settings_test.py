"""
Réglages des tests (`manage.py test`, choisis automatiquement par manage.py).

Les tests tournent contre une base PostGIS jetable (scripts/verifier.sh en
local, service `db` en CI) : jamais contre la base ni le Redis de production.
"""
from .settings import *  # noqa: F401,F403
from .settings import REST_FRAMEWORK

# Cache en mémoire : un test qui vide le cache (config/test_cache.py) ne doit
# jamais atteindre un Redis réel.
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
    "limitation": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "limitation"},
}

# Hachage de mot de passe rapide : aucun test ne porte sur sa robustesse, et
# l'algorithme par défaut coûte volontairement cher à chaque utilisateur créé.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Limitation de débit hors jeu pour l'ensemble des tests (tous viennent de la
# même IP) ; config/test_api.py la teste avec son propre taux.
REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": {"anon": "100000/min"}}
