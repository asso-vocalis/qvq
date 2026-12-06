#!/bin/bash
# Test des décisions de qvq-deploiement, sans Docker ni réseau : le script est
# copié dans un faux dépôt temporaire ; docker, git et la vérification y sont
# remplacés par des simulations qui consignent leurs appels.
# Usage : bash deploiement/test.sh
set -uo pipefail

ici=$(cd "$(dirname "$0")" && pwd)
bac=$(mktemp -d)
trap 'rm -rf "$bac"' EXIT
depot="$bac/depot"
mkdir -p "$bac/bin" "$depot/deploiement" "$depot/.git"
cp "$ici/qvq-deploiement" "$depot/deploiement/"
script="$depot/deploiement/qvq-deploiement"

# --- Simulations -------------------------------------------------------------
cat > "$bac/bin/docker" <<'EOF'
#!/bin/bash
echo "docker $*" >> "$JOURNAL"
[ "$1" = inspect ] && echo "$FAUX_EN_SERVICE"
[ "$1 $2" = "compose config" ] && printf '%s\n' db db_backup redis web worker beat caddy ddclient
# `celery inspect active` : FAUX_TACHES_<n> tâches au n-ième appel (0 par
# défaut), « muet » pour un worker qui ne répond pas.
if [[ "$*" == *"inspect active"* ]]; then
    n=$(( $(cat "$JOURNAL.inspect" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$JOURNAL.inspect"
    var="FAUX_TACHES_$n"; nombre=${!var:-0}
    [ "$nombre" = muet ] && exit 1
    taches=$(for i in $(seq "$nombre"); do printf '{"id": "t%s"}\n' "$i"; done | paste -sd,)
    echo "{\"celery@x\": [$taches]}"
fi
exit 0
EOF
cat > "$bac/bin/git" <<'EOF'
#!/bin/bash
echo "git $*" >> "$JOURNAL"
shift 4   # -c safe.directory=… -C <dépôt>
case "$1" in
    rev-parse) echo "$FAUX_CIBLE" ;;
    merge-base) exit "$FAUX_DIVERGE" ;;
    worktree)
        if [ "$2" = add ]; then
            mkdir -p "$5/scripts"
            printf '#!/bin/sh\necho "verification $FAUX_VERIF" >> "$JOURNAL"\nexit %s\n' \
                "$FAUX_VERIF" > "$5/scripts/verifier.sh"
            chmod +x "$5/scripts/verifier.sh"
        fi ;;
esac
exit 0
EOF
chmod +x "$bac/bin/"*

# --- Scénarios ---------------------------------------------------------------
echecs=0
A=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
B=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb

scenario() {   # nom, code attendu, motif attendu dans le journal ("" = aucun), motif interdit
    local nom=$1 code_attendu=$2 attendu=$3 interdit=$4
    export JOURNAL="$bac/journal" ; : > "$JOURNAL" ; rm -f "$JOURNAL.inspect"
    PATH="$bac/bin:$PATH" bash "$script" > "$bac/sortie" 2>&1
    local code=$?
    local ok=1
    [ "$code" -eq "$code_attendu" ] || ok=0
    [ -z "$attendu" ] || grep -q -- "$attendu" "$JOURNAL" || ok=0
    [ -z "$interdit" ] || ! grep -q -- "$interdit" "$JOURNAL" || ok=0
    if [ "$ok" -eq 1 ]; then echo "OK    $nom"; else
        echo "ÉCHEC $nom (code $code)"; sed 's/^/      /' "$bac/sortie" "$JOURNAL"; echecs=1; fi
}

export FAUX_DIVERGE=0 FAUX_VERIF=0

FAUX_CIBLE=$A FAUX_EN_SERVICE=$A \
    scenario "main déjà en service : rien à faire" 0 "fetch" "worktree"

FAUX_CIBLE=$B FAUX_EN_SERVICE=$A \
    scenario "nouveau commit vérifié : déployé" 0 "compose up -d --no-deps db_backup redis web worker beat caddy ddclient" ""
journal="$bac/journal"
ligne() { grep -n -- "$1" "$journal" | head -1 | cut -d: -f1; }
[ "$(ligne verification)" -lt "$(ligne 'merge --ff-only')" ] \
    || { echo "ÉCHEC avance rapide avant la vérification"; echecs=1; }
grep -q "build --quiet --label org.opencontainers.image.revision=$B" "$journal" \
    || { echo "ÉCHEC image sans révision du commit"; echecs=1; }
# Contexte de construction : le worktree vérifié, jamais le checkout en service.
contexte=$(grep "docker build" "$journal" | awk '{print $NF}')
[ "$contexte" != "$depot/backend" ] && [ "${contexte%/depot/backend}" != "$contexte" ] \
    || { echo "ÉCHEC image construite hors du worktree vérifié ($contexte)"; echecs=1; }
[ "$(ligne 'manage.py migrate')" -lt "$(ligne 'compose up')" ] \
    || { echo "ÉCHEC migrations après la relance"; echecs=1; }
# `db` jamais recréé, ni directement ni comme dépendance (voir le script).
grep -q "compose run --rm --no-deps web python manage.py migrate" "$journal" \
    || { echo "ÉCHEC migration sans --no-deps : db recréé si son tag change"; echecs=1; }
grep "compose up" "$journal" | grep -qw db \
    && { echo "ÉCHEC db relancé par le déploiement"; echecs=1; }
grep -q "worktree remove" "$journal" || { echo "ÉCHEC worktree de vérification non retiré"; echecs=1; }

FAUX_CIBLE=$B FAUX_EN_SERVICE=$A FAUX_VERIF=1 \
    scenario "vérification en échec : rien ne change" 1 "verification 1" "merge --ff-only"
grep -q "docker build\|compose up\|compose run" "$journal" && { echo "ÉCHEC construction malgré l'échec"; echecs=1; }
[ "$(cat "$depot/deploiement/.dernier-echec" 2>/dev/null)" = "$B" ] \
    || { echo "ÉCHEC commit en échec non noté"; echecs=1; }

FAUX_CIBLE=$B FAUX_EN_SERVICE=$A FAUX_VERIF=1 \
    scenario "même commit en échec : pas de nouvelle vérification" 0 "" "worktree"

FAUX_CIBLE=$A FAUX_EN_SERVICE=$B \
    scenario "commit suivant (correctif) : vérifié puis déployé" 0 "compose up" ""
[ ! -e "$depot/deploiement/.dernier-echec" ] || { echo "ÉCHEC trace d'échec non effacée"; echecs=1; }

FAUX_CIBLE=$B FAUX_EN_SERVICE=$A FAUX_DIVERGE=1 \
    scenario "checkout divergent : refus" 1 "" "worktree"

FAUX_CIBLE=$B FAUX_EN_SERVICE=$A FAUX_TACHES_1=2 \
    scenario "tâche Celery en cours : reporté, sans vérification" 0 "inspect active" "worktree"
grep -q "compose up\|merge --ff-only" "$journal" && { echo "ÉCHEC déployé malgré la tâche"; echecs=1; }
[ ! -e "$depot/deploiement/.dernier-echec" ] || { echo "ÉCHEC report noté comme un échec"; echecs=1; }

FAUX_CIBLE=$B FAUX_EN_SERVICE=$A FAUX_TACHES_2=1 \
    scenario "tâche démarrée pendant la vérification : reporté" 0 "verification 0" "merge --ff-only"
grep -q "compose up\|docker build" "$journal" && { echo "ÉCHEC déployé malgré la tâche"; echecs=1; }

FAUX_CIBLE=$B FAUX_EN_SERVICE=$A FAUX_TACHES_1=muet FAUX_TACHES_2=muet \
    scenario "worker muet ou arrêté : déployé quand même" 0 "compose up" ""

exec 8<"$script"; flock 8
FAUX_CIBLE=$B FAUX_EN_SERVICE=$A \
    scenario "déploiement déjà en cours : sortie sans rien faire" 0 "" "git"
exec 8<&-

chmod a-w "$depot/.git"
FAUX_CIBLE=$B FAUX_EN_SERVICE=$A \
    scenario "checkout non modifiable par ce compte : refus" 1 "" "git"
chmod u+w "$depot/.git"

exit "$echecs"
