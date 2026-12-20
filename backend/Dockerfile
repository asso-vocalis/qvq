# Image applicative (web, worker, beat), construite en deux étapes : les
# outils de compilation ne servent qu'au `pip install` et restent dans
# l'étape `construction`, l'image finale n'embarque que l'exécution.
#
FROM python:3.15.2-slim AS construction

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc \
        libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Environnement virtuel : un seul dossier à recopier dans l'image finale.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copié avant le code : tant que requirements.txt ne change pas, Docker
# réutilise le cache de cette couche et ne réinstalle rien.
COPY requirements.txt .
RUN pip install -r requirements.txt

FROM python:3.15.2-slim AS execution

# Logs affichés immédiatement dans `docker compose logs` (pas de buffering stdout/stderr).
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH="/opt/venv/bin:$PATH"

# Bibliothèques d'exécution seulement (pas les paquets -dev) : GeoDjango
# (django.contrib.gis) charge GDAL/GEOS/PROJ via ctypes au démarrage, sans
# paquet pip dédié ; libpq pour PostgreSQL. curl : healthcheck du service web
# (docker-compose.yml). Noms de paquets de Debian 13, la base de
# python:3.14.8-slim : à revoir si l'image de base change de version Debian.
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl \
        libgdal36 \
        libgeos-c1t64 \
        libproj25 \
        libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Utilisateur sans privilèges : une faille applicative ne donne pas root dans
# le conteneur. UID fixe, pour pouvoir donner des droits à ce compte depuis
# l'hôte si besoin.
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin app

COPY --from=construction /opt/venv /opt/venv

WORKDIR /app
COPY --chown=app:app . .

# Fichiers statiques collectés dans l'image : l'image se suffit à elle-même
# (pas de collectstatic au déploiement, pas de dossier staticfiles sur l'hôte).
# Clé et mot de passe factices : collectstatic charge les réglages, qui
# exigent ces secrets, mais ne touche jamais la base. Ces valeurs n'existent
# que le temps de cette commande, pas dans l'image.
RUN DJANGO_SECRET_KEY=construction POSTGRES_PASSWORD=construction \
    python manage.py collectstatic --noinput -v 0 \
    && chown -R app:app /app/staticfiles \
    && chmod +x /app/entrypoint.sh

USER app

ENTRYPOINT ["/app/entrypoint.sh"]

# Commande par défaut du service `web` ; `worker` et `beat` la surchargent dans
# docker-compose.yml (même image, rôles différents). gunicorn plutôt que
# `manage.py runserver` : ce dernier n'est pas fait pour être exposé au-delà de
# la machine de dev (mono-processus, pas d'audit sécurité/perf par Django).
# 3 workers : dimensionné pour un site à faible trafic (bêta), pas une formule
# CPU-count — à revoir si le trafic réel augmente. Logs d'accès/erreurs sur
# stdout/stderr (`-`) pour rester visibles via `docker compose logs web`.
# Format d'accès réduit (date, méthode, chemin, statut, taille, durée) : la
# chaîne de requête et le Referer portent l'adresse tapée ou la position d'un
# visiteur (« Trouver mes élus ») ; le chemin suffit à diagnostiquer.
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", \
     "--workers", "3", "--access-logfile", "-", "--error-logfile", "-", \
     "--access-logformat", "%(t)s \"%(m)s %(U)s\" %(s)s %(B)s %(M)sms"]
