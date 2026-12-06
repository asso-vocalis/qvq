#!/usr/bin/env bash
# Vérification complète avant une merge request — la même qu'en CI
# (.gitlab-ci.yml) : lint, migrations manquantes, tests contre une vraie base
# PostGIS, collectstatic sur une copie propre.
#
# Usage, depuis n'importe quel dossier du dépôt (un worktree de préférence) :
#   scripts/verifier.sh
#
# Tout tourne dans des conteneurs jetables, sur un réseau Docker dédié : la
# pile du projet (base, Redis, secrets, .env) n'est jamais touchée. La base de
# test est un PostGIS neuf : son superuser (mot de passe aléatoire, détruit en
# fin de script) ne fait que ce que le superuser fait aussi en production
# (backend/scripts/preparer_base_test.py) ; migrations et tests tournent
# ensuite sous un rôle `qvq` aux droits de la production, ni superuser ni
# CREATEDB.
set -euo pipefail

racine=$(cd "$(dirname "$0")/.." && pwd)
nom="qvq-verif-$$"
image="$nom:verif"
reseau="$nom"
base="$nom-db"
image_postgis="postgis/postgis:18-3.6-alpine"  # même image que le service `db`

nettoyer() {
    # Par nom exact, jamais par filtre d'image : un filtre `ancestor=` attraperait
    # aussi les conteneurs de la pile en service, construits depuis la même image.
    docker rm -f "$base" >/dev/null 2>&1 || true
    docker network rm "$reseau" >/dev/null 2>&1 || true
    docker rmi "$image" >/dev/null 2>&1 || true
}
trap nettoyer EXIT

etape() { printf '\n==> %s\n' "$*"; }

etape "Construction de l'image ($image)"
docker build -q -t "$image" "$racine/backend" >/dev/null

etape "Base PostGIS jetable ($base)"
docker network create "$reseau" >/dev/null
mot_de_passe=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
mot_de_passe_qvq=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
docker run -d --name "$base" --network "$reseau" \
    -e POSTGRES_PASSWORD="$mot_de_passe" "$image_postgis" >/dev/null
for _ in $(seq 60); do
    docker exec "$base" pg_isready -U postgres -q && break
    sleep 1
done
docker exec "$base" pg_isready -U postgres -q

etape "Lint, migrations, tests, fichiers statiques"
# Clé et mot de passe en clair : ce sont ceux d'une base jetable, sans aucune
# donnée réelle (la convention *_FILE vaut pour les vrais secrets).
docker run --rm --network "$reseau" \
    -e POSTGRES_HOST="$base" \
    -e POSTGRES_SUPERUSER=postgres \
    -e POSTGRES_SUPERUSER_PASSWORD="$mot_de_passe" \
    -e POSTGRES_USER=qvq \
    -e POSTGRES_DB=postgres \
    -e POSTGRES_PASSWORD="$mot_de_passe_qvq" \
    -e DJANGO_SECRET_KEY=verification-jetable \
    -e HOME=/tmp \
    "$image" sh scripts/verifications.sh

etape "Déploiement tiré : décisions de deploiement/qvq-deploiement"
bash "$racine/deploiement/test.sh"

etape "Tout est vert."
