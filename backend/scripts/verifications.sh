#!/bin/sh
# Contrôles exécutés DANS l'image applicative, contre une base PostGIS
# jetable (variables POSTGRES_* fournies par l'appelant : superuser de la base
# jetable, et rôle applicatif que preparer_base_test.py crée avec les droits
# de la production). Source unique pour
# scripts/verifier.sh (local) et .gitlab-ci.yml (CI) : les deux font
# exactement la même vérification.
set -eu

# Outils de dev seulement (les dépendances d'exécution sont déjà dans l'image),
# dans un dossier temporaire : l'environnement virtuel de l'image appartient
# à root et `pip install --user` y est refusé.
outils=$(mktemp -d)
grep -v '^-r' requirements-dev.txt | pip install -q --target "$outils" -r /dev/stdin
export PYTHONPATH="$outils${PYTHONPATH:+:$PYTHONPATH}"

echo "--- flake8"
python -m flake8
echo "--- base de test (rôle applicatif sans privilèges)"
python scripts/preparer_base_test.py
echo "--- migrations manquantes"
python manage.py makemigrations --check --dry-run
echo "--- tests (rôle applicatif, droits de la production)"
# --keepdb : réutilise la base préparée ci-dessus ; le rôle applicatif n'a pas
# le droit de la créer lui-même (pas de CREATEDB, comme en production).
python manage.py test --keepdb
echo "--- collectstatic (copie propre, stockage manifest de production)"
python manage.py collectstatic --noinput -v 0
