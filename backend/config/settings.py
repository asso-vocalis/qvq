"""
Configuration Django du projet "Qui Vote Quoi".

Les secrets ne sont jamais lus en clair dans l'environnement en production :
voir get_secret().
"""

import os
from datetime import timedelta
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR.parent / ".env")


def get_secret(name: str, default: str | None = None) -> str:
    """
    Valeur du secret `name` : contenu du fichier `<NAME>_FILE` (secrets
    Docker), sinon la variable `<NAME>` en clair (dev hors conteneur), sinon
    `default`. Sans aucun des trois, échoue plutôt que de démarrer avec un
    secret vide.
    """
    file_path = os.environ.get(f"{name}_FILE")
    if file_path:
        try:
            return Path(file_path).read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise ImproperlyConfigured(
                f"{name}_FILE pointe vers {file_path}, mais ce fichier est illisible."
            ) from exc

    value = os.environ.get(name, default)
    if value is None:
        raise ImproperlyConfigured(
            f"Secret manquant : définissez {name}_FILE (chemin vers un fichier secret) "
            f"ou {name} (valeur en clair, développement local uniquement)."
        )
    return value


DEBUG = env.bool("DJANGO_DEBUG", default=False)

# Pas de défaut en production : mieux vaut ne pas démarrer qu'avec une clé faible.
SECRET_KEY = get_secret(
    "DJANGO_SECRET_KEY", default="dev-insecure-secret-key" if DEBUG else None
)

ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

# Comparé à l'en-tête Origin, schéma compris (« https://domaine »).
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

# Caddy termine le HTTPS et transmet X-Forwarded-Proto. Sûr parce que Caddy
# est le seul point d'entrée : `web` n'est publié que sur 127.0.0.1.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True

# En dev (HTTP), le navigateur rejetterait un cookie Secure.
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

# Pas de SECURE_SSL_REDIRECT : Caddy redirige déjà vers HTTPS.

#param 2FA et admin path
ADMIN_URL = os.environ.get("ADMIN_URL", "admin/")
TWO_FACTOR_URL = os.environ.get("TWO_FACTOR_URL", "")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.gis",
    # Index GIN et extensions de la recherche sans accents (config/recherche.py).
    "django.contrib.postgres",
    "django.contrib.humanize",
    "django.contrib.sitemaps",
    # Tiers
    "rest_framework",
    "drf_spectacular",
    "drf_spectacular_sidecar",
    "django_celery_beat",
    "django_celery_results",
    # Apps métier du projet
    "apps.elus",
    "apps.partis",
    "apps.scrutins",
    "apps.votes",
    "apps.circonscriptions",
    "apps.elus_territoriaux",
    "apps.territoires",
    "apps.site",
    #2FA
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "two_factor",
    "axes",
]

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Au plus tôt : les statiques n'ont besoin d'aucun autre middleware.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        # `loaders` explicite (incompatible avec APP_DIRS) : Django met en cache
        # les gabarits même en DEBUG, et l'auto-reload ne surveille que les .py.
        # Sans cache en dev, recharger la page suffit.
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.site.context_processors.url_canonique",
            ],
            "loaders": (
                [
                    (
                        "django.template.loaders.cached.Loader",
                        [
                            "django.template.loaders.filesystem.Loader",
                            "django.template.loaders.app_directories.Loader",
                        ],
                    )
                ]
                if not DEBUG
                else [
                    "django.template.loaders.filesystem.Loader",
                    "django.template.loaders.app_directories.Loader",
                ]
            ),
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# --- Base de données ---
DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "NAME": env("POSTGRES_DB", default="qvq"),
        "USER": env("POSTGRES_USER", default="qvq"),
        "PASSWORD": get_secret("POSTGRES_PASSWORD", default="dev-insecure-password" if DEBUG else None),
        "HOST": env("POSTGRES_HOST", default="db"),
        "PORT": env("POSTGRES_PORT", default="5432"),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Europe/Paris"
USE_I18N = True
USE_TZ = True
USE_THOUSAND_SEPARATOR = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# En dev, WhiteNoise sert les statiques des apps sans collectstatic ; en
# production, fichiers hachés et compressés par collectstatic.
WHITENOISE_USE_FINDERS = DEBUG
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Django REST Framework ---
REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # API publique et en lecture seule, par choix (voir CLAUDE.md).
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_PAGINATION_CLASS": "config.pagination.PaginationParCurseur",
    "PAGE_SIZE": 50,
    "DEFAULT_FILTER_BACKENDS": ["config.api.FiltreParChamps"],
    # Par IP, réglable dans .env : de quoi aspirer une table en une heure ou
    # deux, sans que quelques clients saturent les workers qui servent le site.
    "DEFAULT_THROTTLE_CLASSES": ["config.api.LimitationParIP"],
    "DEFAULT_THROTTLE_RATES": {"anon": env("API_DEBIT_MAX", default="120/min")},
    # Sinon tous les clients auraient l'IP de Caddy, donc un seul compteur.
    "NUM_PROXIES": 1,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Qui Vote Quoi — API",
    "DESCRIPTION": (
        "API publique en lecture seule exposant les élus, partis, scrutins et "
        "positions de vote, à des fins de transparence de la vie politique."
    ),
    "VERSION": "0.1.0",
    # Le schéma est déjà servi par /api/schema/.
    "SERVE_INCLUDE_SCHEMA": False,
    # Depuis nos statiques plutôt que cdn.jsdelivr.net (voir requirements.txt).
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "REDOC_DIST": "SIDECAR",
}

# Éditeur du site, pour la page « Mentions légales » (obligations de la LCEN,
# art. 6 III). Lu dans .env : comme le domaine, l'adresse de l'hébergement
# (auto-hébergé) ne doit pas être versionnée. Vide : la page l'indique.
MENTIONS_LEGALES = {
    "association": env("MENTIONS_ASSOCIATION", default="VOCALIS"),
    "siege": env("MENTIONS_SIEGE", default=""),
    "rna": env("MENTIONS_RNA", default=""),
    "directeur_publication": env("MENTIONS_DIRECTEUR_PUBLICATION", default=""),
    "contact": env("MENTIONS_CONTACT", default=""),
    "hebergeur": env("MENTIONS_HEBERGEUR", default=""),
}

# --- Celery ---
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default="redis://redis:6379/0")

# --- Cache (voir config/cache.py pour ce qui est mis en cache et pourquoi) ---
# Même Redis que le broker, autre base. La politique « noeviction » du
# broker convient : le cache ne garde que quelques valeurs à durée de vie.
CACHE_URL = env("CACHE_URL", default="redis://redis:6379/1")
if CACHE_URL == CELERY_BROKER_URL:
    # cache.clear() (FLUSHDB) effacerait les tâches en attente.
    raise ImproperlyConfigured("CACHE_URL doit désigner une autre base Redis que CELERY_BROKER_URL")
# Compteurs de limitation de débit : la base du cache est vidée après
# chaque tâche.
LIMITATION_URL = env("LIMITATION_URL", default="redis://redis:6379/2")
if LIMITATION_URL in (CELERY_BROKER_URL, CACHE_URL):
    raise ImproperlyConfigured("LIMITATION_URL doit désigner sa propre base Redis")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": CACHE_URL,
    },
    "limitation": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": LIMITATION_URL,
    },
}

# Résultats en base plutôt que dans Redis : durables et consultables dans
# l'admin, pour suivre après coup les imports planifiés.
CELERY_RESULT_BACKEND = "django-db"
# Nom et arguments de la tâche, visibles dans la liste de l'admin.
CELERY_RESULT_EXTENDED = True
# Assez pour voir un échec récurrent. django-celery-beat planifie lui-même
# la purge (celery.backend_cleanup).
CELERY_RESULT_EXPIRES = timedelta(days=30)

CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_TRACK_STARTED = True
# Alertes d'échec (config/alertes.py), désactivées sans ALERTES_EMAIL.
# Le relais SMTP interne détient les identifiants : ni authentification
# ni TLS ici, l'envoi ne quitte pas le réseau Docker.
ALERTES_EMAIL = env.list("ALERTES_EMAIL", default=[])
EMAIL_HOST = env("EMAIL_HOST", default="smtp")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
# OVH refuse tout autre expéditeur que la boîte du relais.
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="webmaster@localhost")
EMAIL_TIMEOUT = 30

#2FA
LOGIN_URL = "two_factor:login"
LOGIN_REDIRECT_URL = "/"
#protection bruteforce
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 1   # heures

#AXES - protection bruteforce
#seuil activation
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 1   # heures
#voir la vraie ip derriere caddy
AXES_IPWARE_PROXY_COUNT = 1
AXES_IPWARE_META_PRECEDENCE_ORDER = ["HTTP_X_FORWARDED_FOR", "REMOTE_ADDR"]

# Une source qui ne répond plus sans couper la connexion bloquerait un
# worker indéfiniment. La limite douce fait échouer la tâche proprement,
# la dure tue le processus. Au-dessus de la plus longue exécution
# quotidienne ; imports historiques : config.taches.DUREE_IMPORT_HISTORIQUE.
CELERY_TASK_SOFT_TIME_LIMIT = 3 * 3600
CELERY_TASK_TIME_LIMIT = 3 * 3600 + 600

# Planifications en base, modifiables à chaud dans l'admin.
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"
