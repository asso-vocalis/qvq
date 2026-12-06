#!/bin/sh
# Exécuté automatiquement par l'image officielle postgres au tout premier démarrage
# du conteneur (dossier /docker-entrypoint-initdb.d, uniquement quand le volume de
# données est vide) : voir la doc de l'image "docker-library/postgres".
#
# Pourquoi ce script plutôt que POSTGRES_USER=qvq : si on laisse l'image bootstrap
# le cluster avec POSTGRES_USER=qvq, "qvq" DEVIENT le rôle superuser du cluster (il
# n'existe alors aucun rôle "postgres" distinct). L'application se retrouverait avec
# les pleins pouvoirs sur toute l'instance PostgreSQL, pas seulement sur sa propre
# base — contraire au principe de moindre privilège. Ici, POSTGRES_USER n'est PAS
# défini dans docker-compose.yml : l'image bootstrap donc le cluster avec le rôle
# superuser standard "postgres", et ce script crée ensuite "qvq" comme simple
# propriétaire de sa propre base, sans droit superuser.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" \
     -v qvq_password="$(cat "${QVQ_DB_PASSWORD_FILE}")" <<-'EOSQL'
    CREATE ROLE qvq WITH LOGIN PASSWORD :'qvq_password';
    CREATE DATABASE qvq OWNER qvq;
EOSQL

# Étape séparée, sur la base qvq elle-même (une extension se crée par base, pas
# au niveau du cluster) : ce que seul un superuser peut y créer (PostGIS...),
# listé dans backend/scripts/prerequis_superuser.sql — même fichier que celui
# appliqué à la base de test, pour que les tests tournent avec exactement ces
# droits-là (backend/scripts/preparer_base_test.py). Une fois ces objets
# créés par "postgres", les migrations Django correspondantes (ex:
# CreateExtension("postgis")) deviennent des no-op que "qvq" peut exécuter.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname qvq \
     -f /etc/postgresql/prerequis_superuser.sql
