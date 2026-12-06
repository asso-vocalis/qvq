#!/bin/bash
# Prépare, une fois, le checkout du serveur à être partagé entre son
# propriétaire et le compte de déploiement `gitlab`, via leur groupe commun.
# À lancer par le PROPRIÉTAIRE du dépôt (pas root) :
#   /opt/project/qvq/deploiement/preparer-depot.sh <groupe du dépôt>
#
# - tout le dépôt passe dans ce groupe, dossiers en setgid : les fichiers
#   créés ensuite, par l'un ou l'autre compte, héritent du groupe ;
# - .git et les dossiers deviennent modifiables par le groupe : git remplace
#   les fichiers du checkout (suppression puis création), ce qui ne demande
#   que le droit d'écriture sur leur dossier ;
# - core.sharedRepository=group : git garde ensuite ses propres fichiers
#   modifiables par le groupe, quel que soit le compte qui les écrit.
set -euo pipefail

groupe=${1:?Usage : preparer-depot.sh <groupe>}
depot=$(cd "$(dirname "$0")/.." && pwd)
getent group "$groupe" >/dev/null || { echo "Groupe inconnu : $groupe" >&2; exit 1; }

# backend/staticfiles exclu : ancien collectstatic de l'hôte, plus servi depuis
# l'image immuable, et en partie écrit par root dans un conteneur.
# Seuls les fichiers de ce compte sont modifiés : ceux d'un autre compte (ex:
# secrets/ddclient.conf, réécrit par l'utilisateur interne du conteneur
# ddclient) gardent propriétaire et droits, et sont seulement signalés.
moi=$(id -un)
autres=$(find "$depot" -path "$depot/backend/staticfiles" -prune -o ! -user "$moi" -print)
[ -z "$autres" ] || printf 'Laissés tels quels (autre propriétaire) :\n%s\n' "$autres"
find "$depot" -path "$depot/backend/staticfiles" -prune -o -user "$moi" -print0 \
    | xargs -0 chgrp "$groupe"
find "$depot" -path "$depot/backend/staticfiles" -prune -o -type d -user "$moi" -print0 \
    | xargs -0 chmod g+ws
find "$depot/.git" -user "$moi" -print0 | xargs -0 chmod g+w
git -C "$depot" config core.sharedRepository group
echo "Dépôt partagé avec le groupe $groupe."
