#!/bin/sh
# Point d'entrée commun aux services web/worker/beat (même image Docker, commandes
# différentes passées en CMD/`command:`).
set -e

# Attend que PostgreSQL accepte les connexions TCP avant de lancer la vraie commande.
# Sans ça, le service qui démarre le plus vite (souvent `web`) crashe au premier
# `docker compose up` parce que `db` n'a pas fini son initialisation, ce qui déclenche
# des redémarrages en boucle le temps que Postgres soit prêt.
# Volontairement PAS de `migrate` automatique ici : appliquer les migrations est une
# étape explicite (voir README.md), pour éviter que plusieurs conteneurs (web, worker,
# beat) ne lancent `migrate` en même temps au premier démarrage et se marchent dessus.
host="${POSTGRES_HOST:-db}"
port="${POSTGRES_PORT:-5432}"
echo "Attente de PostgreSQL sur ${host}:${port}..."
until python -c "
import socket, sys
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.settimeout(1)
try:
    s.connect(('${host}', ${port}))
except OSError:
    sys.exit(1)
finally:
    s.close()
"; do
  sleep 1
done
echo "PostgreSQL est prêt."

exec "$@"
