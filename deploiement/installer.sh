#!/bin/bash
# Active (ou retire) le déploiement automatique : une ligne dans la crontab du compte
# dédié `gitlab`, qui lance deploiement/qvq-deploiement toutes les 5 minutes.
# Rien hors du dépôt (la crontab exceptée), pas de root. Depuis un compte
# administrateur :
#
#   sudo -u gitlab /opt/project/qvq/deploiement/installer.sh            active
#   sudo -u gitlab /opt/project/qvq/deploiement/installer.sh --retirer  retire
set -euo pipefail

depot=$(cd "$(dirname "$0")/.." && pwd)
script="$depot/deploiement/qvq-deploiement"
# Marqueur de la ligne, pour la retrouver sans toucher aux autres entrées.
marqueur="# qvq-deploiement"
ligne="*/5 * * * * $script 2>&1 | logger -t qvq-deploiement $marqueur"

crontab_sans_ligne() { crontab -l 2>/dev/null | grep -vF "$marqueur" || true; }

if [ "${1:-}" = "--retirer" ]; then
    crontab_sans_ligne | crontab -
    echo "Déploiement automatique retiré de la crontab."
    exit 0
fi

[ -w "$depot/.git" ] || { echo "$depot/.git non modifiable par $(id -un)" >&2; exit 1; }
cle_ssh="$depot/secrets/deploiement_ssh_ed25519"
[ -O "$cle_ssh" ] && [ "$(stat -c %a "$cle_ssh")" = 600 ] \
    || { echo "$cle_ssh absente, ou pas à $(id -un) en 600 (ssh la refuserait)" >&2; exit 1; }
[ -s "$depot/secrets/known_hosts_gitlab" ] \
    || { echo "secrets/known_hosts_gitlab manquant (voir README « Déployer »)" >&2; exit 1; }

{ crontab_sans_ligne; echo "$ligne"; } | crontab -
echo "Déploiement automatique actif (toutes les 5 minutes)."
echo "Essai immédiat : $script ; journal : journalctl -t qvq-deploiement"
