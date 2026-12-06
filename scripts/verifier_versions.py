#!/usr/bin/env python3
"""Vérifie si les versions figées du projet ont des mises à jour disponibles.

Pourquoi ce script : la vérification des versions était faite à la main
(PyPI, Docker Hub, image par image), une demi-journée à chaque fois. Le
script fait la partie mécanique ; il reste à un humain de lire les notes de
version et de décider. Il ne modifie aucun fichier et ne touche à aucun
conteneur : il lit le dépôt, interroge PyPI, Docker Hub, npm et jsDelivr et, si la commande
`docker` est disponible, lit les images locales.

Ce qui est vérifié :
- `backend/requirements*.txt` : chaque paquet figé en `==` ;
- `docker-compose*.yml` : chaque `image:` dont le tag est figé (les images
  construites localement, `build:`, n'ont pas de tag à comparer) ;
- `backend/Dockerfile` et `docker/*/Dockerfile` : chaque image de base `FROM` ;
- les bibliothèques front copiées dans les statiques (htmx, Alpine.js, Pico,
  MapLibre ; liste `BIBLIOTHEQUES_EMBARQUEES`) : version comparée au registre
  npm, et fichier comparé à celui publié pour cette version (jsDelivr).

Pour chaque élément, trois informations :
- **Correctif** : version plus récente qui ne change que le dernier numéro
  (Django 5.2.17 → 5.2.18, redis:8.10.2 → 8.10.3). En principe sans
  rupture de compatibilité, à appliquer rapidement.
- **Plus récent** : la version la plus récente toutes branches confondues
  (Django 6.x). Montée de version à évaluer : voir le commentaire au-dessus
  de la ligne figée, qui explique souvent pourquoi on reste sur une branche.
- **Image amont reconstruite** : le tag n'a pas changé mais l'image publiée
  n'est plus celle téléchargée ici (correctifs de sécurité de l'OS de base,
  tag « flottant » comme `postgis/postgis:18-3.6-alpine`). Il suffit d'un
  `docker compose pull` puis de recréer le service.

Python 3.9+ et la bibliothèque standard suffisent : aucune installation.

Codes de sortie : 0 tout est à jour, 1 au moins une mise à jour disponible,
2 au moins une source n'a pas pu être interrogée.

Usage, depuis la racine du dépôt : python3 scripts/verifier_versions.py
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent

# Docker Hub renvoie 403/429 si on enchaîne les requêtes sans pause (constaté
# lors des vérifications manuelles) : courte pause entre deux pages, et
# nouvelles tentatives espacées en cas de refus.
PAUSE_ENTRE_REQUETES = 0.5
TENTATIVES = 4

# Les dépôts très actifs (python, postgis) ont des milliers de tags : on ne
# lit que les plus récemment publiés, ce qui couvre toujours les dernières
# versions de chaque branche maintenue.
PAGES_DOCKER_HUB_MAX = 10

USER_AGENT = "qvq-verifier-versions/1.0"


# --- Accès réseau ------------------------------------------------------------

def lire_json(url, en_tetes=None):
    """GET JSON avec nouvelles tentatives sur les refus temporaires."""
    return json.loads(lire_octets(url, en_tetes))


def lire_octets(url, en_tetes=None):
    """GET brut avec nouvelles tentatives sur les refus temporaires."""
    requete = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(en_tetes or {})})
    for tentative in range(TENTATIVES):
        try:
            with urllib.request.urlopen(requete, timeout=60) as reponse:
                return reponse.read()
        except urllib.error.HTTPError as erreur:
            if erreur.code not in (403, 429, 500, 502, 503, 504):
                raise
            if tentative == TENTATIVES - 1:
                raise
            attente = erreur.headers.get("Retry-After")
            time.sleep(int(attente) if attente and attente.isdigit() else 2 ** (tentative + 1))
        except urllib.error.URLError:
            if tentative == TENTATIVES - 1:
                raise
            time.sleep(2 ** (tentative + 1))


# --- Versions ----------------------------------------------------------------

# Versions stables seulement : les pré-versions (a, b, rc, dev) ne sont jamais
# proposées. Les « .postN » (republication d'une même version) sont acceptés.
VERSION_STABLE = re.compile(r"^(\d+(?:\.\d+)*)(?:\.post(\d+))?$")


def cle_version(version):
    """'3.3.6' → (3, 3, 6) ; None pour une pré-version ou un format inconnu."""
    correspondance = VERSION_STABLE.match(version)
    if not correspondance:
        return None
    nombres = tuple(int(n) for n in correspondance.group(1).split("."))
    return nombres + ((int(correspondance.group(2)),) if correspondance.group(2) else ())


def meme_branche(cle, reference):
    """Même version à l'exception du dernier numéro (5.2.17 et 5.2.18)."""
    longueur = len(reference)
    return len(cle) >= longueur and cle[:longueur - 1] == reference[:longueur - 1]


def satisfait_requires_python(specifieur, version_python):
    """Évalue un `requires_python` simple (>=, <=, >, <, ==, !=, ~=, avec .*).

    Renvoie None si le spécifieur n'est pas compris : on l'affiche alors tel
    quel plutôt que de risquer une fausse conclusion.
    """
    if not specifieur:
        return True
    for clause in specifieur.split(","):
        clause = clause.strip()
        correspondance = re.match(r"^(~=|==|!=|>=|<=|>|<)\s*([\d.]+)(\.\*)?$", clause)
        if not correspondance:
            return None
        operateur, texte, joker = correspondance.groups()
        borne = tuple(int(n) for n in texte.strip(".").split("."))
        courant = version_python[:len(borne)] if joker or operateur in ("==", "!=") else version_python
        if operateur == "==" and courant != borne:
            return False
        if operateur == "!=" and courant == borne:
            return False
        if operateur == ">=" and courant < borne:
            return False
        if operateur == "<=" and courant > borne:
            return False
        if operateur == ">" and courant <= borne:
            return False
        if operateur == "<" and courant >= borne:
            return False
        if operateur == "~=" and not (courant >= borne and courant[:len(borne) - 1] == borne[:-1]):
            return False
    return True


# --- Lecture du dépôt --------------------------------------------------------

LIGNE_REQUIREMENT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?==([^\s;#]+)")


def lire_requirements():
    paquets = []
    for fichier in sorted((RACINE / "backend").glob("requirements*.txt")):
        for ligne in fichier.read_text(encoding="utf-8").splitlines():
            correspondance = LIGNE_REQUIREMENT.match(ligne.strip())
            if correspondance:
                paquets.append({
                    "nom": correspondance.group(1),
                    "version": correspondance.group(3),
                    "fichier": str(fichier.relative_to(RACINE)),
                })
    return paquets


def lire_images():
    images = []
    for fichier in sorted(RACINE.glob("docker-compose*.yml")):
        for ligne in fichier.read_text(encoding="utf-8").splitlines():
            correspondance = re.match(r"^\s*image:\s*['\"]?([^\s'\"#]+)", ligne)
            # Une image paramétrée (${...}) désigne une image construite par le
            # projet lui-même : rien à comparer à un registre public.
            if correspondance and "$" not in correspondance.group(1):
                images.append({"image": correspondance.group(1), "fichier": str(fichier.relative_to(RACINE))})
    dockerfiles = [RACINE / "backend" / "Dockerfile", *sorted(RACINE.glob("docker/*/Dockerfile"))]
    for fichier in dockerfiles:
        if not fichier.exists():
            continue
        etapes = set()
        for ligne in fichier.read_text(encoding="utf-8").splitlines():
            correspondance = re.match(r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?", ligne, re.I)
            if not correspondance:
                continue
            # `FROM builder` (multi-stage) désigne une étape précédente, pas une image.
            if correspondance.group(1) not in etapes:
                images.append({"image": correspondance.group(1), "fichier": str(fichier.relative_to(RACINE))})
            if correspondance.group(2):
                etapes.add(correspondance.group(2))
    return images


def version_python_du_dockerfile():
    """Version de Python de l'image de production, pour vérifier les requires_python."""
    dockerfile = RACINE / "backend" / "Dockerfile"
    if dockerfile.exists():
        correspondance = re.search(r"^FROM\s+python:(\d+)\.(\d+)", dockerfile.read_text(encoding="utf-8"), re.M)
        if correspondance:
            return int(correspondance.group(1)), int(correspondance.group(2))
    return None


# --- PyPI --------------------------------------------------------------------

def verifier_paquet(paquet, version_python):
    nom = paquet["nom"]
    resultat = {**paquet, "composant": nom, "correctif": None, "plus_recent": None, "remarques": []}
    donnees = lire_json(f"https://pypi.org/pypi/{urllib.parse.quote(nom)}/json")
    actuelle = cle_version(paquet["version"])
    if actuelle is None:
        resultat["remarques"].append("version actuelle non comparable (pré-version ?)")
        return resultat

    candidates = {}
    for version, fichiers in donnees["releases"].items():
        cle = cle_version(version)
        # Une version dont tous les fichiers ont été retirés (« yanked ») ne
        # doit pas être proposée.
        if cle is None or not fichiers or all(f.get("yanked") for f in fichiers):
            continue
        candidates[cle] = (version, fichiers[0].get("requires_python"))

    correctifs = [cle for cle in candidates if cle > actuelle and meme_branche(cle, actuelle)]
    if correctifs:
        resultat["correctif"] = candidates[max(correctifs)][0]
    plus_recente = max(candidates, default=None)
    if plus_recente and plus_recente > actuelle and (not correctifs or plus_recente != max(correctifs)):
        resultat["plus_recent"] = candidates[plus_recente][0]

    for cle_proposee in filter(None, [max(correctifs) if correctifs else None, plus_recente]):
        version, requires_python = candidates[cle_proposee]
        if cle_proposee <= actuelle or not version_python:
            continue
        compatible = satisfait_requires_python(requires_python, version_python)
        if compatible is False:
            resultat["remarques"].append(
                f"{version} exige Python {requires_python} (image : {'.'.join(map(str, version_python))})")
        elif compatible is None:
            resultat["remarques"].append(f"{version} : requires_python « {requires_python} » à vérifier")

    if resultat["correctif"] or resultat["plus_recent"]:
        urls = donnees["info"].get("project_urls") or {}
        notes = next((u for c, u in urls.items()
                      if re.search(r"change|release|history|news", c, re.I)), None)
        resultat["remarques"].append(f"notes de version : {notes or f'https://pypi.org/project/{nom}/#history'}")
    return resultat


# --- Bibliothèques front embarquées (npm) ------------------------------------

# Le front n'a pas d'étape de build (voir CLAUDE.md) : htmx, Alpine.js, Pico
# et MapLibre sont copiés tels quels dans les statiques, sans package.json
# où lire leur version. Chaque bibliothèque est donc décrite ici : paquet npm
# d'origine, fichiers copiés (avec leur chemin dans le paquet publié), et
# motif qui retrouve la version dans le premier fichier. Une nouvelle
# bibliothèque embarquée s'ajoute à cette liste ; un fichier `*.min.*` absent
# de la liste est signalé.
STATIQUES = "backend/apps/site/static/site"
BIBLIOTHEQUES_EMBARQUEES = [
    {"paquet": "htmx.org", "motif": r'version:"(\d+\.\d+\.\d+)"',
     "fichiers": {f"{STATIQUES}/js/htmx.min.js": "dist/htmx.min.js"},
     "notes": "https://github.com/bigskysoftware/htmx/releases"},
    {"paquet": "alpinejs", "motif": r'version:"(\d+\.\d+\.\d+)"',
     "fichiers": {f"{STATIQUES}/js/alpine.min.js": "dist/cdn.min.js"},
     "notes": "https://github.com/alpinejs/alpine/releases"},
    {"paquet": "@picocss/pico", "motif": r"Pico CSS \S* v(\d+\.\d+\.\d+)",
     "fichiers": {f"{STATIQUES}/css/pico.classless.min.css": "css/pico.classless.min.css"},
     "notes": "https://github.com/picocss/pico/releases"},
    {"paquet": "maplibre-gl", "motif": r"maplibre-gl-js/blob/v(\d+\.\d+\.\d+)/",
     # Depuis la version 6, module ES seul (voir site/_maplibre.html) : le
     # bundle principal et son worker, versionnés ensemble.
     "fichiers": {f"{STATIQUES}/js/maplibre-gl.mjs": "dist/maplibre-gl.mjs",
                  f"{STATIQUES}/js/maplibre-gl-worker.mjs": "dist/maplibre-gl-worker.mjs",
                  f"{STATIQUES}/css/maplibre-gl.css": "dist/maplibre-gl.css"},
     "notes": "https://github.com/maplibre/maplibre-gl-js/releases"},
]


def bibliotheques_non_declarees():
    declares = {f for b in BIBLIOTHEQUES_EMBARQUEES for f in b["fichiers"]}
    return sorted(str(f.relative_to(RACINE)) for f in RACINE.glob("backend/apps/*/static/**/*.min.*")
                  if str(f.relative_to(RACINE)) not in declares and not f.name.endswith(".map"))


def verifier_bibliotheque(bibliotheque):
    paquet = bibliotheque["paquet"]
    fichiers = list(bibliotheque["fichiers"])
    resultat = {"composant": paquet, "version": None, "fichier": ", ".join(Path(f).name for f in fichiers),
                "correctif": None, "plus_recent": None, "remarques": []}
    texte = (RACINE / fichiers[0]).read_text(encoding="utf-8", errors="replace")
    trouve = re.search(bibliotheque["motif"], texte)
    if not trouve:
        resultat["remarques"].append(f"version introuvable dans {fichiers[0]} : motif à corriger")
        return resultat
    resultat["version"] = trouve.group(1)
    actuelle = cle_version(resultat["version"])

    # Métadonnées « abrégées » du registre npm : la liste des versions sans
    # le détail de chacune (plusieurs Mo de moins pour maplibre-gl).
    donnees = lire_json(f"https://registry.npmjs.org/{paquet.replace('/', '%2F')}",
                        {"Accept": "application/vnd.npm.install-v1+json"})
    candidates = {cle: v for v in donnees["versions"] if (cle := cle_version(v))}
    correctifs = [cle for cle in candidates if cle > actuelle and meme_branche(cle, actuelle)]
    if correctifs:
        resultat["correctif"] = candidates[max(correctifs)]
    plus_recente = max(candidates, default=None)
    if plus_recente and plus_recente > actuelle and (not correctifs or plus_recente != max(correctifs)):
        resultat["plus_recent"] = candidates[plus_recente]
        resultat["remarques"].append(
            "nouvelle branche : vérifier qu'elle fournit encore un fichier utilisable sans build")

    # Fichier embarqué identique à celui publié pour cette version ? Attrape
    # une copie retouchée à la main ou une version mal détectée.
    for local, chemin in bibliotheque["fichiers"].items():
        publie = lire_octets(f"https://cdn.jsdelivr.net/npm/{paquet}@{resultat['version']}/{chemin}")
        if (RACINE / local).read_bytes() != publie:
            resultat["remarques"].append(
                f"{Path(local).name} diffère du fichier publié {paquet}@{resultat['version']}/{chemin}")
            resultat["anomalie"] = True
        time.sleep(PAUSE_ENTRE_REQUETES)

    if resultat["correctif"] or resultat["plus_recent"]:
        resultat["remarques"].append(f"notes de version : {bibliotheque['notes']}")
    return resultat


# --- Docker Hub --------------------------------------------------------------

HASH = re.compile(r"^[0-9a-f]{7,40}$")


def modele_de_tag(tag):
    """Expression régulière qui reconnaît les tags de même forme que `tag`.

    Chaque nombre devient un groupe capturé ('8.10.2-alpine' reconnaît
    '8.10.3-alpine' mais pas '8.10.3-bookworm') ; un segment qui ressemble à
    un hash de commit ('18-alpine-d257e5d') devient un joker non comparé.
    """
    morceaux = []
    for segment in tag.split("-"):
        if HASH.match(segment) and re.search(r"[a-f]", segment) and re.search(r"\d", segment):
            morceaux.append("[0-9a-f]{7,40}")
        else:
            morceaux.append("".join(r"(\d+)" if p.isdigit() else re.escape(p)
                                    for p in re.split(r"(\d+)", segment) if p))
    return re.compile("^" + "-".join(morceaux) + "$")


def decouper_image(reference):
    nom, _, tag = reference.partition(":")
    premier = nom.split("/")[0]
    if "/" in nom and ("." in premier or ":" in premier or premier == "localhost"):
        return None, None, tag
    if "/" not in nom:
        nom = f"library/{nom}"
    return nom, nom.removeprefix("library/"), tag or "latest"


def digest_local(reference):
    """Digest de l'image téléchargée ici, None si docker est absent ou l'image inconnue."""
    if not shutil.which("docker"):
        return None
    try:
        sortie = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{json .RepoDigests}}", reference],
            capture_output=True, text=True, timeout=30, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    digests = json.loads(sortie or "null") or []
    return {d.partition("@")[2] for d in digests} or None


def verifier_image(image):
    reference = image["image"]
    resultat = {**image, "composant": reference.partition(":")[0], "version": reference.partition(":")[2],
                "correctif": None, "plus_recent": None, "remarques": []}
    depot, nom_affiche, tag = decouper_image(reference)
    if depot is None:
        resultat["remarques"].append("registre autre que Docker Hub : à vérifier à la main")
        return resultat
    resultat["composant"] = nom_affiche
    modele = modele_de_tag(tag)
    actuelle = modele.match(tag)
    if not actuelle or not actuelle.groups():
        resultat["remarques"].append("tag sans numéro de version (latest ?) : à figer")
        return resultat
    cle_actuelle = tuple(int(n) for n in actuelle.groups())

    # Le filtre `name` (sous-chaîne) réduit la pagination sur les gros dépôts :
    # on cherche la partie non numérique la plus longue du tag ('-alpine').
    fragments = [f for f in re.split(r"\d+|[0-9a-f]{7,40}", tag) if len(f) > 1]
    filtre = max(fragments, key=len) if fragments else ""
    url = (f"https://hub.docker.com/v2/repositories/{depot}/tags/?page_size=100&ordering=last_updated"
           + (f"&name={urllib.parse.quote(filtre)}" if filtre else ""))

    tags = {}
    for _ in range(PAGES_DOCKER_HUB_MAX):
        page = lire_json(url)
        for entree in page.get("results", []):
            tags[entree["name"]] = entree
        url = page.get("next")
        if not url:
            break
        time.sleep(PAUSE_ENTRE_REQUETES)

    candidats = []
    for nom_tag, entree in tags.items():
        correspondance = modele.match(nom_tag)
        if correspondance:
            candidats.append((tuple(int(n) for n in correspondance.groups()), entree.get("last_updated") or "", nom_tag))

    if len(cle_actuelle) == 1:
        # Un seul numéro ('18-alpine-<hash>') : pas de branche, une nouvelle
        # publication porte le même numéro avec un autre hash.
        correctifs = [c for c in candidats if c[0] == cle_actuelle and c[2] != tag
                      and c[1] > tags.get(tag, {}).get("last_updated", "")]
    else:
        correctifs = [c for c in candidats if c[0] > cle_actuelle and meme_branche(c[0], cle_actuelle)]
    if correctifs:
        resultat["correctif"] = max(correctifs)[2]
    plus_recent = max(candidats, default=None)
    if plus_recent and plus_recent[0] > cle_actuelle and (not correctifs or plus_recent != max(correctifs)):
        resultat["plus_recent"] = plus_recent[2]

    if tag not in tags:
        resultat["remarques"].append("tag actuel introuvable parmi les tags récents (retiré ou très ancien ?)")
    else:
        local = digest_local(reference)
        if local and tags[tag].get("digest") and tags[tag]["digest"] not in local:
            resultat["remarques"].append(
                "image amont reconstruite sous le même tag : `docker compose pull` puis recréer le service")
            resultat["reconstruite"] = True

    if resultat["correctif"] or resultat["plus_recent"] or resultat.get("reconstruite"):
        page_hub = (f"https://hub.docker.com/_/{nom_affiche}" if depot.startswith("library/")
                    else f"https://hub.docker.com/r/{depot}/tags")
        resultat["remarques"].append(f"tags : {page_hub}")
    return resultat


# --- Affichage ---------------------------------------------------------------

def afficher(titre, resultats):
    print(f"\n== {titre} ==\n")
    colonnes = [("Composant", "composant"), ("Actuel", "version"), ("Correctif", "correctif"),
                ("Plus récent", "plus_recent"), ("Fichier", "fichier")]
    lignes = [[str(r.get(cle) or "—") for _, cle in colonnes] for r in resultats]
    largeurs = [max(len(t), *(len(l[i]) for l in lignes)) if lignes else len(t)
                for i, (t, _) in enumerate(colonnes)]
    print("  ".join(t.ljust(largeurs[i]) for i, (t, _) in enumerate(colonnes)))
    print("  ".join("-" * l for l in largeurs))
    for resultat, ligne in zip(resultats, lignes):
        print("  ".join(v.ljust(largeurs[i]) for i, v in enumerate(ligne)))
        for remarque in resultat["remarques"]:
            print(f"    ↳ {remarque}")


def main():
    parser = argparse.ArgumentParser(
        description="Liste les mises à jour disponibles pour les paquets Python, les images Docker "
                    "et les bibliothèques front embarquées.")
    parser.add_argument("--json", action="store_true", help="sortie JSON (pour un outil ou une CI)")
    arguments = parser.parse_args()

    version_python = version_python_du_dockerfile()
    erreurs = []
    resultats = {"Paquets Python (PyPI)": [], "Images Docker (Docker Hub)": [],
                 "Bibliothèques front embarquées (npm)": []}

    for paquet in lire_requirements():
        try:
            resultats["Paquets Python (PyPI)"].append(verifier_paquet(paquet, version_python))
        except (urllib.error.URLError, ValueError, KeyError) as erreur:
            erreurs.append(f"{paquet['nom']} : {erreur}")
    vues = set()
    for image in lire_images():
        if image["image"] in vues:
            continue
        vues.add(image["image"])
        try:
            resultats["Images Docker (Docker Hub)"].append(verifier_image(image))
        except (urllib.error.URLError, ValueError, KeyError) as erreur:
            erreurs.append(f"{image['image']} : {erreur}")
        time.sleep(PAUSE_ENTRE_REQUETES)
    for bibliotheque in BIBLIOTHEQUES_EMBARQUEES:
        try:
            resultats["Bibliothèques front embarquées (npm)"].append(verifier_bibliotheque(bibliotheque))
        except (urllib.error.URLError, OSError, ValueError, KeyError) as erreur:
            erreurs.append(f"{bibliotheque['paquet']} : {erreur}")
    non_declarees = bibliotheques_non_declarees()

    a_mettre_a_jour = [r for groupe in resultats.values() for r in groupe
                       if r["correctif"] or r["plus_recent"] or r.get("reconstruite") or r.get("anomalie")]

    if arguments.json:
        json.dump({"resultats": resultats, "non_declarees": non_declarees, "erreurs": erreurs}, sys.stdout, ensure_ascii=False, indent=2)
        print()
    else:
        for titre, groupe in resultats.items():
            afficher(titre, groupe)
        if non_declarees:
            print("\n== Fichiers embarqués absents de BIBLIOTHEQUES_EMBARQUEES (à déclarer) ==\n")
            for fichier in non_declarees:
                print(f"  {fichier}")
        if erreurs:
            print("\n== Sources non interrogées ==\n")
            for erreur in erreurs:
                print(f"  {erreur}")
        print(f"\n{len(a_mettre_a_jour)} élément(s) avec une mise à jour disponible ou une anomalie.")
        if shutil.which("docker") is None:
            print("Commande docker absente : images reconstruites sous le même tag non détectées.")

    if erreurs:
        return 2
    return 1 if a_mettre_a_jour or non_declarees else 0


if __name__ == "__main__":
    sys.exit(main())
