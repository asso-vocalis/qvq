# Qui Vote Quoi

Site citoyen affichant les positions de vote des élus (députés, sénateurs,
eurodéputés) et de leurs partis, ainsi que les élus locaux (maires,
conseillers municipaux/EPCI/départementaux/régionaux), dans un but de
transparence de la vie politique.

Voir [`CLAUDE.md`](CLAUDE.md) pour les conventions de contribution et
[`docs/architecture.md`](docs/architecture.md) pour le détail des choix
d'architecture.

## Stack

- Backend : Django 5.2 LTS + Django REST Framework — API documentée via
  drf-spectacular sur `/api/docs/`
- Front-end : templates Django server-rendered (SEO-friendly) + htmx pour
  l'interactivité ponctuelle, Pico.css (vendored, pas de build JS/CSS) — voir
  `docs/architecture.md`
- Base de données : PostgreSQL 18
- Tâches asynchrones : Celery + Celery Beat, broker Redis
- Environnement : Docker Compose (`db`, `db_backup`, `redis`, `web`, `worker`, `beat`,
  `pgadmin`, `caddy`, `ddclient`, `smtp`)

## Prérequis

- Docker et Docker Compose (plugin `docker compose`, pas l'ancien `docker-compose`)
- Rien d'autre : Python/PostgreSQL/Redis tournent uniquement dans les conteneurs.

Sous Windows, deux points spécifiques à cet environnement :

- Les fichiers versionnés doivent garder des **fins de ligne LF** : `.gitattributes`
  (`* text=auto eol=lf`) l'impose, y compris quand `core.autocrlf=true` est actif.
  Sans cela, `docker/postgres/10-init-qvq-role.sh` est monté en CRLF dans le
  conteneur et PostgreSQL refuse de l'exécuter (`/bin/sh^M: bad interpreter`), le
  rôle `qvq` n'est jamais créé et `db` reste `unhealthy`.
- L'étape 2 ci-dessous appelle `python3` sur la machine hôte : sans Python
  installé, passer par WSL (`wsl python3 -c ...`) ou OpenSSL (`openssl rand
  -base64 32`).

## Installation

### 1. Copier la configuration d'exemple

```bash
cp .env.example .env
```

`.env` contient de la configuration **non sensible** (nom de la base, hôtes,
URLs Redis...). Il est ignoré par git : à adapter librement en local sans risque
de le committer par erreur.

### 2. Générer les secrets

Le mot de passe PostgreSQL et la clé secrète Django ne passent jamais par une
variable d'environnement en clair : ils vivent dans des fichiers sous `secrets/`,
montés par Docker Compose dans `/run/secrets/` à l'intérieur des conteneurs (voir
`docs/architecture.md`). Ces fichiers sont ignorés par git (seuls les
`secrets/*.txt.example`, des gabarits sans valeur réelle, sont versionnés).

```bash
mkdir -p secrets

# Mot de passe du superuser PostgreSQL "postgres" (bootstrap du cluster uniquement,
# l'application ne s'en sert jamais — voir docs/architecture.md)
python3 -c "import secrets; print(secrets.token_urlsafe(32))" > secrets/postgres_password.txt

# Mot de passe du rôle applicatif "qvq" (propriétaire de sa seule base "qvq",
# sans droit superuser) : c'est celui que Django/Celery utilisent réellement
python3 -c "import secrets; print(secrets.token_urlsafe(32))" > secrets/qvq_db_password.txt

# Clé secrète Django
python3 -c "
import secrets
alphabet = 'abcdefghijklmnopqrstuvwxyz0123456789!@#\$%^&*(-_=+)'
print(''.join(secrets.choice(alphabet) for _ in range(50)))
" > secrets/django_secret_key.txt

# Mot de passe du superuser Django créé à l'étape 5 (usage local uniquement)
python3 -c "import secrets; print(secrets.token_urlsafe(16))" > secrets/django_superuser_password.txt

# Mot de passe de la boîte OVH du relais SMTP (alertes d'échec des imports) :
# vide tant que les alertes ne sont pas configurées, mais le fichier doit
# exister, sinon Docker Compose refuse de démarrer.
touch secrets/smtp_relais_password.txt

# Mot de passe de connexion à l'UI pgAdmin (étape 6)
python3 -c "import secrets; print(secrets.token_urlsafe(16))" > secrets/pgadmin_password.txt

# 640 : lisibles par leur propriétaire et leur groupe seulement. web/worker/beat
# tournent sous un utilisateur sans privilèges qui lit les secrets par ce
# groupe (group_add de docker-compose.yml) : renseigner son gid dans .env.
chmod 640 secrets/*.txt
echo "QVQ_SECRETS_GID=$(stat -c %g secrets/django_secret_key.txt)" >> .env
# qvq_db_password.txt et pgadmin_password.txt doivent rester lisibles par tous :
# le script d'init PostgreSQL (docker/postgres/10-init-qvq-role.sh) tourne en tant
# qu'utilisateur "postgres" non-root, et pgAdmin en tant qu'uid 5050 — ni l'un ni
# l'autre ne peut lire un fichier 0600 appartenant à un autre utilisateur. Seuls
# ces deux secrets sont concernés.
chmod 644 secrets/qvq_db_password.txt secrets/pgadmin_password.txt
```

### 3. Démarrer les services

```bash
# Image applicative (web, worker et beat partagent la même) : construite une
# fois, avant le premier démarrage.
docker compose build web
docker compose up -d
docker compose ps
```

Les 6 services (`db`, `redis`, `web`, `worker`, `beat`, `pgadmin`) doivent apparaître
`healthy`/`Up`. Au tout premier démarrage, `db` doit passer `healthy` avant que
`web`/`worker`/`beat` ne démarrent réellement (géré par les `depends_on:
condition: service_healthy` de `docker-compose.yml`) — c'est normal si ça prend
quelques secondes.

### 4. Appliquer les migrations

Volontairement **pas automatique** au démarrage du conteneur (voir
`backend/entrypoint.sh` et `docs/architecture.md`) : à lancer explicitement,
une seule fois, depuis le service `web`.

```bash
docker compose exec web python manage.py makemigrations
docker compose exec web python manage.py migrate
```

Si `beat` a démarré avant que les migrations ne soient appliquées, il aura
échoué faute des tables `django_celery_beat` — le relancer une fois la base migrée :

```bash
docker compose restart beat
```

### 5. Créer un superuser

```bash
docker compose exec web python manage.py createsuperuser
```

Ou en non-interactif, avec le mot de passe généré à l'étape 2 :

```bash
docker compose exec \
  -e DJANGO_SUPERUSER_PASSWORD="$(cat secrets/django_superuser_password.txt)" \
  web python manage.py createsuperuser --noinput \
  --username admin --email vous@example.com
```

### 6. Vérifier

Voir la section [Routes disponibles](#routes-disponibles) ci-dessous pour la liste
complète ; à minima, http://localhost:8000/api/docs/ et http://localhost:8000/admin/
doivent répondre.

### 7. (Production) Ouverture publique HTTPS

Le site peut être exposé publiquement en HTTPS sur un nom de domaine via un
reverse proxy Caddy (`caddy`, HTTPS automatique Let's Encrypt) et un service
`ddclient` qui tient à jour un enregistrement DynHost OVH (nécessaire si votre
box n'a pas d'IP publique fixe) — voir `docs/architecture.md`, "Caddy : TLS +
reverse proxy public, DDNS OVH". Le domaine n'est codé en dur nulle part dans
ce dépôt : `docker/caddy/Caddyfile` le lit depuis la variable d'environnement
`CADDY_DOMAIN` (`.env`, jamais commitée).

Avant l'ouverture publique, renseigner aussi les variables `MENTIONS_*` de
`.env` (siège et numéro RNA de l'association, responsable de la publication,
contact, hébergeur) : la page `/mentions-legales/` affiche « à compléter » à
la place de chaque valeur manquante. Voir `docs/audit-cnil.md`.

**Préalables manuels, en dehors de ce dépôt :**

1. Chez votre registrar DNS (OVH) : créer un DynHost pour votre sous-domaine
   (Domaines > `<votredomaine>` > Zone DNS > DynHost > Ajouter un DynHost),
   récupérer l'identifiant/mot de passe DynHost généré (distinct de votre
   compte OVH principal).
2. Sur votre box internet : rediriger les ports 80/TCP et 443/TCP (+443/UDP si
   possible, pour HTTP/3) vers l'IP locale du serveur. Le port 80 sert
   uniquement à la redirection automatique HTTP->HTTPS de Caddy (aucune config
   requise pour ça) — le challenge ACME lui-même utilise TLS-ALPN-01 (entièrement
   via le 443), voir `docs/architecture.md`.

**Configuration de ce dépôt :**

```bash
cp secrets/ddclient.conf.example secrets/ddclient.conf
# Éditer secrets/ddclient.conf : renseigner login/password DynHost (étape 1) ET
# remplacer la dernière ligne (nom de domaine) par votre sous-domaine réel.
chmod 600 secrets/ddclient.conf
```

Ajouter votre domaine à `.env` (remplacer `votredomaine.example.com`) :

```
CADDY_DOMAIN=votredomaine.example.com
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,votredomaine.example.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://votredomaine.example.com
```

**Démarrage :**

```bash
# ddclient peut démarrer avant que la redirection de ports (préalable 2) soit
# faite : il ne fait que des requêtes sortantes vers OVH.
docker compose up -d ddclient
docker compose logs -f ddclient   # vérifier une mise à jour DynHost réussie

# Une fois le DNS à jour ET le port 443 joignable depuis Internet :
docker compose up -d web caddy
docker compose logs -f caddy      # vérifier l'obtention du certificat Let's Encrypt
```

`web` n'est alors plus publié que sur `127.0.0.1:8000` (accès de debug local
uniquement) : Caddy devient l'unique point d'entrée public.

## Routes disponibles

Toutes les routes `/api/*` sont **publiques et en lecture seule** (`GET`/`HEAD`/
`OPTIONS` uniquement, pas d'authentification requise — voir `CLAUDE.md`) : c'est un
choix délibéré, pas un endpoint d'écriture manquant. Les listes sont paginées
**par curseur**, réponse au format `{"next", "previous", "results"}` : on
parcourt une liste en suivant le lien `next` jusqu'à ce qu'il vaille `null`.
Les résultats sont triés par `id` ; 50 par page, ou `?page_size=N` (500 au
plus). Il n'y a ni nombre total de résultats ni accès direct à la page N :
c'est ce qui rend une page profonde aussi rapide que la première (voir
`docs/architecture.md`, « API publique : pagination par curseur »).

Filtres (égalité stricte, une valeur mal formée renvoie une erreur 400,
tous décrits dans `/api/docs/`) : `/api/votes/?elu=<id>&scrutin=<id>`,
`/api/partis/appartenances/?elu=&parti=`, `/api/scrutins/?loi=&chambre=`,
`/api/scrutins/etapes/?loi=`, `/api/elus/?chambre=&mandat_en_cours=true`,
`/api/elus-territoriaux/?echelon=&commune_code=`. Débit limité par adresse
IP (`API_DEBIT_MAX` dans `.env`, 120 requêtes par minute par défaut) : au-delà,
réponse 429 avec un en-tête `Retry-After`.

```bash
# Tous les votes, page après page
url="https://<domaine>/api/votes/?page_size=500"
while [ "$url" != "null" ]; do
  page=$(curl -s "$url"); echo "$page" | jq -c '.results[]'
  url=$(echo "$page" | jq -r '.next')
done
```

| Méthode | Route                          | Description                                              |
|---------|---------------------------------|------------------------------------------------------------|
| GET     | `/`                              | Front-end public : accueil (derniers scrutins)             |
| GET     | `/elus/`                         | Front-end : liste des élus (filtre par chambre via htmx)   |
| GET     | `/elus/<slug>/`                  | Front-end : fiche d'un élu (votes, appartenance)            |
| GET     | `/partis/`                       | Front-end : liste des partis                                |
| GET     | `/partis/<slug>/`                | Front-end : fiche d'un parti (élus membres)                 |
| GET     | `/lois/`                         | Front-end : liste des lois (dossiers législatifs), triée par nombre de scrutins |
| GET     | `/lois/<slug>/`                  | Front-end : détail d'une loi (tous ses scrutins)             |
| GET     | `/scrutins/`                     | Front-end : liste des scrutins                               |
| GET     | `/scrutins/<slug>/`              | Front-end : détail d'un scrutin (votes par élu)              |
| GET     | `/circonscriptions/`             | Front-end : "Trouver mes élus" — député/sénateurs, maire et élus locaux, à partir d'une adresse ou d'un point sur la carte |
| GET     | `/mentions-legales/`             | Front-end : mentions légales, sources et licences, données personnelles |
| GET     | `/etat-des-donnees/`             | Front-end : état des imports par source (dernier résultat, date de mise à jour) ; résumé en une ligne chargé en bas de chaque page |
| GET     | `/accessibilite/`                | Front-end : déclaration d'accessibilité (RGAA 4.1.2), grille dans `docs/audit-rgaa.md` |
| GET     | `/plan-du-site/`                 | Front-end : plan du site (second système de navigation, RGAA 12.1) |
| GET     | `/comprendre/`                   | Front-end : comment lire le site (schéma), transparence, neutralité, règles de tri et de calcul |
| GET     | `/sitemap.xml`                  | Plan du site pour les moteurs de recherche (index des sections `/sitemap-<section>.xml`) |
| GET     | `/robots.txt`                   | Règles d'exploration des robots (admin, API et fragments htmx exclus) |
| GET     | `/admin/`                       | Admin Django (authentification requise)                    |
| GET     | `/admin/django_celery_results/taskresult/` | Historique d'exécution des tâches planifiées (succès/échec, durée, traceback) |
| GET     | `/api/docs/`                    | Documentation interactive de l'API (Swagger UI)             |
| GET     | `/api/redoc/`                   | Documentation interactive de l'API (Redoc)                  |
| GET     | `/api/schema/`                  | Schéma OpenAPI brut (JSON/YAML)                             |
| GET     | `/api/elus/`                    | Liste des élus                                              |
| GET     | `/api/elus/{id}/`               | Détail d'un élu                                             |
| GET     | `/api/partis/`                  | Liste des partis/groupes politiques                         |
| GET     | `/api/partis/{id}/`             | Détail d'un parti                                            |
| GET     | `/api/partis/appartenances/`    | Liste de l'historique d'appartenance élu ↔ parti             |
| GET     | `/api/partis/appartenances/{id}/` | Détail d'une appartenance                                  |
| GET     | `/api/scrutins/lois/`           | Liste des lois (dossiers législatifs)                        |
| GET     | `/api/scrutins/lois/{id}/`      | Détail d'une loi                                             |
| GET     | `/api/scrutins/etapes/`         | Étapes des dossiers législatifs (`?loi=<id>` pour une loi)   |
| GET     | `/api/scrutins/etapes/{id}/`    | Détail d'une étape                                           |
| GET     | `/api/scrutins/`                | Liste des scrutins                                           |
| GET     | `/api/scrutins/{id}/`           | Détail d'un scrutin                                          |
| GET     | `/api/votes/`                   | Liste des positions de vote (élu × scrutin)                  |
| GET     | `/api/votes/{id}/`              | Détail d'une position de vote                                |
| GET     | `/api/circonscriptions/`        | Liste des circonscriptions législatives (sans leur tracé)     |
| GET     | `/api/circonscriptions/{id}/`   | Détail d'une circonscription                                 |

Hors périmètre Django, sur un port dédié :

| URL                        | Description                                                                 |
|-----------------------------|-------------------------------------------------------------------------------|
| http://localhost:5050/     | pgAdmin (requêtage direct de la base). Connexion : email = `PGADMIN_DEFAULT_EMAIL` (`.env`), mot de passe = `secrets/pgadmin_password.txt`. Serveur "Qui Vote Quoi (db)" pré-configuré ; mot de passe PostgreSQL à saisir ensuite depuis `secrets/postgres_password.txt`. |

## Import des données open data

Les connecteurs Assemblée nationale **et** Sénat sont implémentés (voir
`docs/architecture.md`, "Connecteurs d'import open data").

Une planification par défaut (Celery Beat) est créée automatiquement via des
migrations de données (une par app, ex:
`apps/elus/migrations/0003_planification_import_elus.py`) : `migrate` crée
les `PeriodicTask`/`CrontabSchedule` correspondantes dans
`django_celery_beat` si elles n'existent pas déjà. Décalage volontaire entre
les horaires pour respecter l'ordre de dépendance entre tâches (chacune
suppose que la précédente a tourné), et pour que le pipeline Sénat démarre
après la fin du pipeline AN plutôt que de cumuler leur charge :

| Tâche | Fréquence | Horaire (Europe/Paris) |
| --- | --- | --- |
| `importer_elus_depuis_source` (AN) | quotidienne | 3h00 |
| `importer_partis_depuis_source` (AN) | quotidienne | 3h30 |
| `importer_scrutins_depuis_source` (AN) | quotidienne | 4h00 |
| `importer_rattachements_scrutin_dossier_depuis_source` (AN) | quotidienne | 4h30 |
| `importer_votes_depuis_source` (AN) | quotidienne | 5h00 |
| `importer_etapes_lois_depuis_source` (AN) | quotidienne | 5h15 |
| `importer_roles_legislatifs_depuis_source` (AN) | quotidienne | 5h30 |
| `importer_exposes_sommaires_depuis_source` (AN) | quotidienne | 5h40 |
| `importer_elus_depuis_senat` | quotidienne | 6h00 |
| `importer_partis_depuis_senat` | quotidienne | 6h30 |
| `importer_scrutins_depuis_senat` | quotidienne | 7h00 |
| `importer_etapes_lois_depuis_senat` | quotidienne | 7h40 |
| `importer_votes_depuis_senat` | quotidienne | 8h00 |
| `importer_roles_legislatifs_depuis_senat` | quotidienne | 8h30 |
| `importer_photos_elus` (copie locale des photos AN et PE) | quotidienne | 11h30 |
| `rattacher_elus_territoriaux_aux_parlementaires` (mandats locaux) | quotidienne | 12h00 |
| `importer_liens_wikipedia` (Wikidata, trois chambres) | hebdomadaire (dimanche) | 12h00 |

Ajustable ensuite dans `/admin/django_celery_beat/periodictask/` (activer/
désactiver, changer l'horaire) sans repasser par une migration.

Pour un premier import immédiat plutôt que d'attendre la prochaine occurrence
planifiée (ex: tout de suite après `migrate` sur une base vide), lancer
manuellement **dans cet ordre** (chaque tâche suppose que la précédente a
tourné) :

```bash
docker compose exec web python manage.py shell -c "
from apps.elus.tasks import importer_elus_depuis_source
from apps.partis.tasks import importer_partis_depuis_source
from apps.scrutins.tasks import importer_scrutins_depuis_source
from apps.votes.tasks import importer_votes_depuis_source

print(importer_elus_depuis_source())
print(importer_partis_depuis_source())
print(importer_scrutins_depuis_source())
print(importer_votes_depuis_source())
"
```

Sur la législature courante (17e), ça représente environ 580 élus, 12 groupes
parlementaires et plus d'1,1 million de votes nominatifs sur ~8300 scrutins —
compter 3 à 5 minutes au total (l'essentiel du temps est le téléchargement et
l'upsert en masse des votes, voir `apps/votes/tasks.py`).

Une 5e tâche, optionnelle et plus lente, enrichit les scrutins-amendements avec
l'exposé sommaire de leur auteur (à lancer après les 4 précédentes) :

```bash
docker compose exec web python manage.py shell -c "
from apps.scrutins.tasks import importer_exposes_sommaires_depuis_source
print(importer_exposes_sommaires_depuis_source())
"
```

Compter environ une minute : cette tâche télécharge l'archive scrutins et
l'archive "amendements" complète de l'AN (~300 Mo, via un fichier
temporaire), puis rapproche chaque scrutin de son amendement par séance et
numéro (voir `docs/architecture.md`). Planifiée, elle ne regarde que les
scrutins du dernier mois ; pour un premier import, ou pour recalculer aussi
les exposés existants, passer `retraiter=True` :

```bash
docker compose exec web python manage.py shell -c "
from apps.scrutins.tasks import importer_exposes_sommaires_depuis_source
print(importer_exposes_sommaires_depuis_source(retraiter=True))
"
```

Une 6e tâche rattache à chaque loi ses auteurs et rapporteurs (à lancer après
`importer_scrutins_depuis_source`, affichés sur la fiche de chaque élu
concerné) :

```bash
docker compose exec web python manage.py shell -c "
from apps.scrutins.tasks import importer_roles_legislatifs_depuis_source
print(importer_roles_legislatifs_depuis_source())
"
```

Quelques secondes (archive ~10 Mo). Voir `docs/architecture.md` ("Auteurs et
rapporteurs de lois") pour le détail du rapprochement et sa limitation :
n'attache un rôle qu'aux élus déjà connus en base.

Une 7e tâche complète le rattachement `Scrutin.loi` là où l'annotation
directe est absente (à lancer après `importer_scrutins_depuis_source`, avant
`importer_roles_legislatifs_depuis_source` pour que les lois qu'elle crée
soient déjà disponibles au même run) :

```bash
docker compose exec web python manage.py shell -c "
from apps.scrutins.tasks import importer_rattachements_scrutin_dossier_depuis_source
print(importer_rattachements_scrutin_dossier_depuis_source())
"
```

Quelques secondes (même archive que la tâche précédente). Voir
`docs/architecture.md` ("Rattachement scrutin/dossier via voteRef") pour le
détail et sa couverture, partielle par construction.

Une 8e tâche importe les étapes de chaque dossier (commission, séance,
navette, CMP, promulgation...), en déduit le statut de chaque loi et crée
les lois examinées sans scrutin public (à lancer après la précédente, avant
`importer_roles_legislatifs_depuis_source` pour que les lois créées
reçoivent leurs auteurs/rapporteurs) :

```bash
docker compose exec web python manage.py shell -c "
from apps.scrutins.tasks import importer_etapes_lois_depuis_source
print(importer_etapes_lois_depuis_source())
"
```

Une vingtaine de secondes. Voir `docs/architecture.md` ("Étapes des
dossiers législatifs et statut des lois"). Elle fusionne aussi dans leur loi
AN les lois déjà importées depuis le Sénat pour le même texte (une seule
fiche par loi) — voir "Fusion des lois Sénat
dans la loi AN du même texte".

### Sénat

Planifié via Celery Beat comme l'AN (voir le tableau ci-dessus). Pour un
premier import immédiat plutôt que d'attendre la prochaine occurrence
planifiée, lancer manuellement **dans cet ordre** (même principe de
dépendance que l'AN) :

```bash
docker compose exec web python manage.py shell -c "
from apps.elus.tasks import importer_elus_depuis_senat
from apps.partis.tasks import importer_partis_depuis_senat
from apps.scrutins.tasks import importer_scrutins_depuis_senat
from apps.votes.tasks import importer_votes_depuis_senat

print(importer_elus_depuis_senat())
print(importer_partis_depuis_senat())
print(importer_scrutins_depuis_senat())
print(importer_votes_depuis_senat())
"
```

Couvre les sénateurs actuellement en mandat (plus tout sénateur ayant depuis
quitté ses fonctions mais ayant voté sur un scrutin importé, pour des
décomptes de vote complets — voir `docs/architecture.md`) et les scrutins
depuis la session 2020-2021 (`integrations.senat.SESSIONS` à étendre d'une
entrée chaque nouvelle session, dès son ouverture en octobre). Les sessions
2006 à 2019 relèvent de tâches manuelles distinctes, voir
"Législatures/sessions antérieures (historique)" ci-dessous. Compter environ
8 minutes au total : élus + partis sont rapides (quelques secondes), la
majeure partie du temps est passée sur scrutins et votes, qui font une
requête HTTP par scrutin (pas d'archive bulk côté Sénat, voir
`docs/architecture.md`).

Une 5e tâche rattache à chaque loi ses auteurs et rapporteurs (à lancer après
`importer_scrutins_depuis_senat`, sur la base d'un rapprochement par nom —
voir `docs/architecture.md`) :

```bash
docker compose exec web python manage.py shell -c "
from apps.scrutins.tasks import importer_roles_legislatifs_depuis_senat
print(importer_roles_legislatifs_depuis_senat())
"
```

Une requête HTTP par dossier (241 constatés à la conception, comme
`importer_scrutins_depuis_senat`) : compter quelques minutes. N'attache un
rôle qu'à un sénateur déjà connu en base (actif, ou "ancien" déjà importé
via les votes) — ne crée jamais de nouveau sénateur par simple rapprochement
de nom, contrairement au connecteur votes.

Une 6e tâche donne leur parcours (frise, statut) aux lois du Sénat sans
dossier AN, depuis le dump « dosleg » de data.senat.fr (à lancer après
`importer_scrutins_depuis_senat`, qui crée ces lois — voir
`docs/architecture.md`, "Parcours des lois du Sénat sans dossier AN") :

```bash
docker compose exec web python manage.py shell -c "
from apps.scrutins.tasks import importer_etapes_lois_depuis_senat
print(importer_etapes_lois_depuis_senat())
"
```

Un seul téléchargement, de quelques secondes ; elle traite toutes les
sessions à chaque passage, historique compris.

### Parlement européen

Élus français de la 10e mandature, leurs groupes, les scrutins nominatifs et
les votes, depuis l'API open data du Parlement européen
(`backend/integrations/parlement_europeen.py`). Les tâches quotidiennes
(`importer_*_depuis_parlement_europeen`) sont planifiées via Celery Beat et
ne revisitent que les séances des derniers jours. Pour une base vide, le
backfill de toute la mandature est manuel, scrutins avant votes :

```bash
docker compose exec web python manage.py shell -c "
from apps.elus.tasks import importer_elus_depuis_parlement_europeen
from apps.partis.tasks import importer_partis_depuis_parlement_europeen
from apps.scrutins.tasks import importer_scrutins_historique_parlement_europeen
from apps.votes.tasks import importer_votes_historique_parlement_europeen

print(importer_elus_depuis_parlement_europeen())
print(importer_partis_depuis_parlement_europeen())
print(importer_scrutins_historique_parlement_europeen())
print(importer_votes_historique_parlement_europeen())
"
```

L'API limite fortement le débit (attente automatique sur chaque HTTP 429) :
le backfill complet prend plusieurs heures.

Chaque scrutin reçoit un titre lisible ("<intitulé du texte> — <partie
votée>", le libellé brut de la source restant affiché comme référence
officielle) et est rattaché à la `Loi` de sa procédure européenne, créée au
besoin — voir `docs/architecture.md`, "Lois et titres des scrutins du
Parlement européen". Les scrutins importés **avant** cette fonctionnalité
s'enrichissent une seule fois avec une tâche manuelle, qui reparcourt les
séances sans redemander chaque décision (plusieurs heures elle aussi,
relançable sans risque ; `annee_depart=2026` pour reprendre après une
interruption) :

```bash
docker compose exec web python manage.py shell -c "
from apps.scrutins.tasks import enrichir_scrutins_parlement_europeen
print(enrichir_scrutins_parlement_europeen())
"
```

Les fiches loi européennes affichent la synthèse officielle du texte adopté,
lue sur l'Observatoire législatif du Parlement (voir `docs/architecture.md`,
"Synthèse officielle des textes adoptés par le Parlement européen"). L'import
quotidien ne cherche que celles des lois votées récemment ; pour une base
vide ou après la mise en service, l'historique est manuel (deux requêtes par
loi, relançable sans risque) :

```bash
docker compose exec web python manage.py shell -c "
from apps.scrutins.tasks import importer_syntheses_parlement_europeen
print(importer_syntheses_parlement_europeen(toutes=True))
"
```

### Circonscriptions (recherche par adresse/carte)

Référentiel des circonscriptions législatives (voir `docs/architecture.md`,
"Recherche d'élus par circonscription"), nécessaire à la page `/circonscriptions/`.
Import **manuel uniquement**, jamais planifié via Celery Beat (les contours ne
changent qu'à un redécoupage électoral) — une seule fois suffit, typiquement à
la mise en production de cette fonctionnalité :

```bash
docker compose exec web python manage.py shell -c "
from apps.circonscriptions.tasks import importer_circonscriptions_depuis_source
print(importer_circonscriptions_depuis_source())
"
```

Quelques secondes (fichier GeoJSON ~10 Mo, 559 circonscriptions : les 539
de métropole et de Corse, plus les 20 de Guadeloupe, Martinique, Guyane,
La Réunion, Mayotte et Saint-Pierre-et-Miquelon).

Les 7 circonscriptions de Nouvelle-Calédonie, Polynésie française,
Wallis-et-Futuna et Saint-Barthélemy/Saint-Martin, absentes de ce jeu, se
lisent dans OpenStreetMap (licence ODbL) par une seconde tâche, elle aussi
manuelle et indépendante de la première :

```bash
docker compose exec web python manage.py shell -c "
from apps.circonscriptions.tasks import importer_circonscriptions_outre_mer_depuis_osm
print(importer_circonscriptions_outre_mer_depuis_osm())
"
```

Une à deux minutes (géométries générées à la demande par
polygons.openstreetmap.fr). Les 11 circonscriptions des Français établis
hors de France n'ont de contours dans aucune des deux sources : créées par
une migration (sans géométrie) avec la liste de leurs pays
(`PaysFrancaisEtranger` : correction ponctuelle dans l'admin, redécoupage
par une nouvelle migration de données), elles se résolvent par le
sélecteur de pays de "Trouver mes élus" — voir `docs/architecture.md` pour
le détail.

### Contours des territoires (région, département, EPCI, commune)

Contours administratifs affichables sur la carte de `/circonscriptions/` et de
l'accueil, pour les quatre échelons que le visiteur peut choisir d'afficher
(voir `docs/architecture.md`, "Carte des territoires"). Importés depuis la
publication Etalab des contours administratifs (ADMIN EXPRESS/IGN), manuel
uniquement comme le référentiel des circonscriptions — ces contours ne
changent qu'à la publication annuelle d'un nouveau millésime, dont la
référence est épinglée dans `integrations/contours_administratifs.py` :

```bash
docker compose exec web python manage.py shell -c "
from apps.territoires.tasks import importer_contours_administratifs_depuis_source
print(importer_contours_administratifs_depuis_source())
"
```

Une trentaine de secondes (~11,6 Mo de contours, géométrie simplifiée à ~1 km
par la source, puis ~5 Mo pour la liste des bureaux de vote, qui donne la ou
les circonscriptions de chaque commune).

### Couleurs politiques de la carte

Précalcule la couleur du parti majoritaire parmi les parlementaires de chaque
territoire affichable (région, département, EPCI, commune, circonscription).
L'endpoint de la carte se contente ensuite de lire ces colonnes, ce qui a
divisé par dix son temps de réponse.

Planifié chaque jour à 06:45 via Celery Beat (créé par
`apps/territoires/migrations/0004_planification_cartes_politiques.py`), juste
après le dernier import d'élus et de partis. À relancer à la main après un
import d'élus manuel ou un import de contours :

```bash
docker compose exec web python manage.py shell -c "
from apps.territoires.tasks import recalculer_cartes_politiques
print(recalculer_cartes_politiques())
"
```


### Référentiel commune (COG INSEE)

Correspondance commune → canton/département/région (voir
`docs/architecture.md`, "Extension aux élus territoriaux"), nécessaire pour
que `/circonscriptions/` ("Trouver mes élus") résolve aussi les conseillers
départementaux et régionaux. Planifié mensuellement via Celery Beat (créé par
`apps/elus_territoriaux/migrations/0004_planification_import_communes_referentiel.py`).
Pour un premier import immédiat :

```bash
docker compose exec web python manage.py shell -c "
from apps.elus_territoriaux.tasks import importer_communes_referentiel_depuis_source
print(importer_communes_referentiel_depuis_source())
"
```

Quelques dizaines de secondes (~37 000 communes). L'URL source
(`integrations.cog_insee.URL_COMMUNES`) référence un millésime annuel daté
(pas de permalien stable comme le RNE) : à mettre à jour manuellement une
fois par an, voir `docs/architecture.md`.

### Législatures/sessions antérieures (historique)

Périmètre étendu une législature/session à la fois au-delà de celle couverte
ci-dessus (voir `docs/architecture.md`, "Historique de législatures/sessions
antérieures") :

- **AN — 14e, 15e et 16e législatures** (`integrations.assemblee_nationale.
  LEGISLATURES_ANTERIEURES`, une **liste** — ajouter une législature de plus
  à l'avenir ne demande qu'une entrée dans cette liste, pas de nouvelle
  tâche) : 7 tâches dédiées, **jamais planifiées via Celery Beat** (une
  législature terminée ne change plus jamais — import ponctuel, typiquement
  une fois par législature ajoutée, à rejouer seulement si les données
  doivent être reconstruites). À lancer manuellement **dans cet ordre**
  (`importer_rattachements_scrutin_dossier_legislatures_anterieures` puis
  `importer_etapes_lois_legislatures_anterieures` avant
  `importer_roles_legislatifs_legislatures_anterieures`, pour que les `Loi`
  qu'elles créent soient déjà disponibles à l'attribution des rôles) :

  ```bash
  docker compose exec web python manage.py shell -c "
  from apps.elus.tasks import importer_elus_legislatures_anterieures
  from apps.partis.tasks import importer_partis_legislatures_anterieures
  from apps.scrutins.tasks import importer_scrutins_legislatures_anterieures
  from apps.votes.tasks import importer_votes_legislatures_anterieures
  from apps.scrutins.tasks import importer_rattachements_scrutin_dossier_legislatures_anterieures
  from apps.scrutins.tasks import importer_etapes_lois_legislatures_anterieures
  from apps.scrutins.tasks import importer_roles_legislatifs_legislatures_anterieures

  print(importer_elus_legislatures_anterieures())
  print(importer_partis_legislatures_anterieures())
  print(importer_scrutins_legislatures_anterieures())
  print(importer_votes_legislatures_anterieures())
  print(importer_rattachements_scrutin_dossier_legislatures_anterieures())
  print(importer_etapes_lois_legislatures_anterieures())
  print(importer_roles_legislatifs_legislatures_anterieures())
  "
  ```

  `importer_elus_legislatures_anterieures` ne **crée** que les élus absents
  de la base (`get_or_create`) : un député réélu d'une législature à l'autre,
  déjà en base via l'import courant, n'est jamais modifié par cet import
  historique — ses données de mandat actuelles restent celles, à jour, de la
  législature courante. `importer_partis_legislatures_anterieures`, en
  revanche, complète le parcours d'appartenance politique de CE même député
  avec ses périodes antérieures (additif par construction, aucun risque
  d'écraser sa période courante). Les exposés sommaires d'amendements ne
  sont **pas** couverts pour ces législatures (hors périmètre pour cette
  itération, prochaine étape).

  **Aucune loi rattachée pour la 14e, la 15e ni la 16e via l'annotation
  directe, constaté à l'import réel** : contrairement à la 17e (~31 % de
  couverture), les archives scrutins de ces législatures ne portent tout
  simplement pas le champ `objet.dossierLegislatif` (absent, pas juste vide,
  vérifié sur l'intégralité des scrutins des trois) — cette annotation de la
  source semble n'exister qu'à partir de la 17e. **Couverture partielle
  ajoutée depuis** via un mécanisme complémentaire (voir "Rattachement
  scrutin/dossier via voteRef" plus bas) — pas un remplacement complet,
  seule une partie des scrutins de décision finale est concernée. Élus,
  scrutins et votes de la 14e/15e/16e restent, eux, complets.

  **Point technique réel pour la 15e** : ses archives scrutins/dossiers
  législatifs portent un nom de fichier différent (suffixe `_XV`, ex.
  `Scrutins_XV.json.zip`) de celui utilisé depuis la 16e — géré
  automatiquement par le connecteur (`_SUFFIXE_LEGISLATURE`), rien à faire
  de particulier pour lancer cet import.

  **Point technique réel pour la 14e, plus profond que pour la 15e** : ses
  archives scrutins/dossiers législatifs ne sont pas seulement nommées
  différemment (suffixe `_XIV`), elles regroupent **tous** les scrutins/
  dossiers dans un **unique fichier JSON**, pas un fichier par élément comme
  depuis la 15e — format abandonné par l'AN à partir de la 15e. Géré
  automatiquement par le connecteur (`_ARCHIVES_MONOFICHIER`, voir
  `docs/architecture.md`), rien à faire de particulier pour lancer cet
  import non plus.

  **Couverture des votes de la 14e incomplète, limite de source assumée** :
  quand un groupe politique vote intégralement en bloc dans sa position
  majoritaire, l'archive de la 14e ne nomme individuellement que les
  dissidents et les non-votants — pas les membres ayant simplement suivi la
  ligne du groupe, dont l'identité n'existe donc nulle part dans cette
  source pour ce cas (~110 000 votes nominatifs reconstitués contre
  ~188 000 votes agrégés sur l'ensemble de la législature, soit un écart
  d'environ 42 % — voir `docs/architecture.md`, point 7). Pas corrigible côté
  code : aucune inférence n'est faite pour deviner qui a voté avec son
  groupe. Les législatures 15e/16e/17e n'ont pas cette limite (décompte
  nominatif toujours complet).

- **Sénat — sessions 2020, 2021 et 2022** : `integrations.senat.SESSIONS`
  inclut désormais `"2020"`, `"2021"` et `"2022"` (sessions précédant le
  renouvellement partiel de 2023). Contrairement à l'AN, aucune tâche dédiée :
  les 3 tâches Sénat existantes déjà planifiées via Beat
  (`importer_scrutins_depuis_senat`, `importer_votes_depuis_senat`,
  `importer_roles_legislatifs_depuis_senat`) parcourent `SESSIONS` et
  absorbent automatiquement ces sessions dès le prochain run (planifié ou
  manuel, voir la commande Sénat ci-dessus) — cohérent avec le fonctionnement
  existant sur les sessions plus récentes, déjà closes mais toujours
  rescrapées quotidiennement.

- **Sénat — sessions 2006 à 2019** (`integrations.senat.SESSIONS_ANTERIEURES`,
  2006 étant la plus ancienne session publiée par senat.fr) : deux tâches
  dédiées, **jamais planifiées via Celery Beat** (même principe que les
  législatures AN antérieures : une session close ne change plus). À lancer
  manuellement, scrutins avant votes :

  ```bash
  docker compose exec web python manage.py shell -c "
  from apps.scrutins.tasks import importer_scrutins_sessions_anterieures_senat
  from apps.votes.tasks import importer_votes_sessions_anterieures_senat

  print(importer_scrutins_sessions_anterieures_senat())
  print(importer_votes_sessions_anterieures_senat())
  "
  ```

  Les sénateurs de ces sessions qui ne sont plus en fonction sont créés à la
  volée pendant l'import des votes, comme pour les sessions récentes (voir
  `docs/architecture.md`).


## Développement courant

```bash
# Logs d'un service
docker compose logs -f web

# Shell Django
docker compose exec web python manage.py shell

# Migrations : écrites dans un worktree, puis vérifiées par scripts/verifier.sh
# (l'image immuable ne voit pas le code de l'hôte, makemigrations ne peut pas
# y écrire). Sur un serveur de dev (docker-compose.dev.yml), le code est
# monté et ces commandes marchent dans le conteneur :
docker compose exec web python manage.py makemigrations
```

### Déployer

Le site sert le code de l'**image** (`docker-compose.yml`) : un checkout ou un
worktree sur l'hôte ne change rien tant que l'image en service n'a pas changé.
Les fichiers statiques sont collectés pendant la construction de l'image.

**Voie normale, automatique** : merger dans `main` suffit. Dans les 5 minutes,
le serveur récupère le nouveau commit, le vérifie (`scripts/verifier.sh`,
environ deux minutes), puis, si tout est vert, avance le checkout, construit
l'image, passe les migrations et relance `web`, `worker` et `beat`
(`deploiement/qvq-deploiement`, lancé par la crontab du compte dédié
`gitlab`). Un commit dont la vérification échoue n'est pas déployé : le site
reste sur la version précédente jusqu'au correctif suivant.

```bash
journalctl -t qvq-deploiement -n 30                              # ce qui a été déployé, ou pourquoi pas
sudo -u gitlab /opt/project/qvq/deploiement/qvq-deploiement      # sans attendre les 5 minutes
```

Le runner GitLab, hébergé par un tiers, n'a aucun accès au serveur, et le
registre d'images de ce GitLab n'est pas joignable depuis le serveur : c'est
le serveur qui construit son image. Tout reste dans le dépôt (`deploiement/`,
`secrets/`) : rien dans `/etc`, aucune unité systemd. Seul secret côté
serveur : une deploy key SSH en lecture seule du dépôt.

Mise en place, une fois :

1. **Compte `gitlab`** (root) : sans shell de connexion, membre de `docker`
   (Compose et construction ; ce groupe vaut root) et du groupe du dépôt.
   ```bash
   groupe=$(stat -c %G /opt/project/qvq)      # groupe propriétaire du dépôt
   sudo useradd --create-home --shell /usr/sbin/nologin --groups docker,"$groupe" gitlab
   sudo passwd -l gitlab
   ```
2. **Dépôt partagé** avec ce groupe (par le propriétaire du dépôt) :
   ```bash
   /opt/project/qvq/deploiement/preparer-depot.sh "$(stat -c %G /opt/project/qvq)"
   ```
3. **Deploy key** pour `git fetch` : générée par le compte `gitlab`, dans
   `secrets/` (ignoré par git), puis la clé **publique** ajoutée dans GitLab,
   *Settings › Repository › Deploy keys*, **sans** « Grant write permissions ».
   ```bash
   sudo -u gitlab ssh-keygen -t ed25519 -N "" -C qvq-deploiement \
     -f /opt/project/qvq/secrets/deploiement_ssh_ed25519
   cat /opt/project/qvq/secrets/deploiement_ssh_ed25519.pub
   ```
   Clé d'hôte du serveur GitLab, hors de git (comme tout ce qui est propre à
   l'infrastructure) : récupérée, puis son empreinte comparée à celle déjà
   connue du compte qui pousse sur ce GitLab avant de l'accepter.
   ```bash
   hote=$(git -C /opt/project/qvq remote get-url origin | sed -E 's#^ssh://[^@]+@([^:/]+):?([0-9]*)/.*#\1 \2#')
   set -- $hote
   ssh-keyscan -t ed25519 -p "${2:-22}" "$1" > /opt/project/qvq/secrets/known_hosts_gitlab
   ssh-keygen -lf /opt/project/qvq/secrets/known_hosts_gitlab    # empreinte à comparer
   ```
4. **Essai, puis activation** (crontab du compte `gitlab`) :
   ```bash
   sudo -u gitlab /opt/project/qvq/deploiement/qvq-deploiement
   sudo -u gitlab /opt/project/qvq/deploiement/installer.sh
   ```
   Désactivation : `sudo -u gitlab /opt/project/qvq/deploiement/installer.sh --retirer`.

**Voie manuelle** (dépannage, ou sans CI) : reconstruire l'image sur l'hôte.
Une fois le déploiement automatique actif, une image construite à la main
(sans le commit dans son étiquette) est remplacée au passage suivant par
celle de `origin/main` : merger plutôt que construire à la main.

```bash
git fetch origin main && git merge --ff-only origin/main
docker compose build web
# Migrations AVANT de remplacer les conteneurs, avec la nouvelle image :
docker compose run --rm --no-deps web python manage.py migrate
docker compose up -d --no-deps $(docker compose config --services | grep -vx db)
```

Tous les services sauf `db` sont relancés : Compose ne recrée que ceux dont
la configuration ou le tag d'image a changé dans `docker-compose.yml`
(nouveau tag de ddclient, de Caddy...) et ne touche pas aux autres.
`--no-deps` empêche que `db` soit recréé en tant que dépendance de `web`.
Le déploiement automatique attend qu'aucune tâche Celery ne tourne (un
import interrompu ne serait pas rejoué) : un merge pendant les imports de
nuit n'est déployé qu'à leur fin. Le journal le signale
(« déploiement de … reporté »).

Restent à faire à la main :

- **`db`** : jamais recréé sans surveillance, un tag d'une autre version
  majeure de PostgreSQL ne sait pas lire les données existantes. Après
  lecture des notes de version : `docker compose up -d db`.
- **Une image republiée sous le même tag** (« image amont reconstruite » de
  `scripts/verifier_versions.py`) : `docker compose pull <service>` puis
  `docker compose up -d <service>`.
- **Le Caddyfile** : monté depuis l'hôte, sa modification ne change pas la
  configuration Compose, donc pas de recréation : `docker compose restart caddy`.
- **Prérequis superuser** (`backend/scripts/prerequis_superuser.sql`) : ce que
  le rôle applicatif `qvq` n'a pas le droit de créer (extension non
  « trusted », fonction en C). Appliqué automatiquement à un volume neuf et à
  la base de test ; sur la base en service, **avant de merger** une MR qui
  modifie ce fichier (sinon la migration qui en dépend échoue au
  déploiement) :
  ```bash
  docker compose exec -T db psql -v ON_ERROR_STOP=1 -U postgres -d qvq \
    < backend/scripts/prerequis_superuser.sql
  ```
  Le fichier est idempotent : le rejouer ne change rien.
- **Nouveau secret déclaré dans `docker-compose.yml`** (ex:
  `secrets/smtp_relais_password.txt`) : créer le fichier sur le serveur
  **avant de merger**, sinon Compose refuse de démarrer et le déploiement
  échoue (`touch` suffit pour un secret optionnel, comme celui du relais).

**Alertes d'échec des imports** : un e-mail part à chaque tâche Celery en
échec définitif (après ses nouvelles tentatives), avec l'erreur et la fin du
traceback. Django l'envoie au relais SMTP interne (service `smtp`), qui le
transmet au SMTP d'OVH avec une boîte du domaine : l'IP résidentielle du
serveur ne peut pas envoyer elle-même (voir `docs/architecture.md`). Pour les
activer :

1. créer la boîte d'envoi dans l'espace client OVH (ex: `alertes@<domaine>`) ;
2. dans `.env` : `SMTP_RELAIS_UTILISATEUR` (cette adresse),
   `DEFAULT_FROM_EMAIL` (la même) et `ALERTES_EMAIL` (destinataires,
   séparés par des virgules) ;
3. son mot de passe dans `secrets/smtp_relais_password.txt` ;
4. `docker compose up -d smtp worker`, puis tester :
```bash
docker compose exec worker python manage.py shell -c \
  "from django.conf import settings; from django.core.mail import send_mail; send_mail('Test alerte', 'ok', None, settings.ALERTES_EMAIL)"
docker compose logs --tail 5 smtp   # « status=sent » attendu
```

Serveur de **développement** uniquement : ajouter
`COMPOSE_FILE=docker-compose.yml:docker-compose.dev.yml` (et `QVQ_UID`/`QVQ_GID`,
le compte qui possède le checkout) dans son `.env` pour remonter le code de
l'hôte dans les conteneurs — voir `docker-compose.dev.yml`.

### Vérifier avant une merge request

```bash
scripts/verifier.sh
```

Lint (flake8, voir `backend/.flake8`), migrations manquantes, tests et
`collectstatic`, dans des conteneurs jetables sur un réseau Docker dédié,
contre une base PostGIS neuve détruite en fin de script : la pile du projet
(base, Redis, secrets, `.env`) n'est jamais touchée. Compter une à deux
minutes. Doit finir sur « Tout est vert. » avant toute merge request ; c'est
la même vérification que la CI (`.gitlab-ci.yml`). `manage.py test` ne se
lance plus directement contre la pile : la base de production n'autorise pas
la création de la base de test.

### Vérifier les versions des dépendances

Les versions sont toutes figées : paquets Python en `==` dans
`backend/requirements*.txt`, images Docker par tag exact dans
`docker-compose.yml` et les `Dockerfile`, bibliothèques front copiées dans
`backend/apps/site/static/site/` (htmx, Alpine.js, Pico, MapLibre). Rien ne
se met donc à jour tout
seul, et la vérification se fait à la main, par exemple une fois par mois et
à chaque annonce de faille de sécurité sur Django, PostgreSQL ou Redis. Le
script suivant fait la partie mécanique (Python 3.9+ sur l'hôte, aucune
dépendance, aucun fichier modifié) :

```bash
python3 scripts/verifier_versions.py
```

Il interroge PyPI, Docker Hub, npm et jsDelivr (moins d'une minute) et
affiche, pour chaque paquet, image et bibliothèque :

- **Correctif** : version qui ne change que le dernier numéro
  (`5.2.17` → `5.2.18`). À appliquer sans attendre, après lecture rapide des
  notes de version dont le lien est affiché.
- **Plus récent** : nouvelle version majeure ou mineure (Django 6.x). À
  évaluer : lire d'abord le commentaire au-dessus de la ligne figée, qui
  explique souvent pourquoi on reste sur une branche (Django : branche LTS).
- **Image amont reconstruite** (si `docker` est disponible) : même tag, mais
  l'image publiée a changé depuis le dernier téléchargement (correctifs de
  l'OS de base, tag flottant comme `postgis/postgis:18-3.6-alpine`).
- **Bibliothèque front différente du fichier publié** : la copie embarquée
  n'est pas le fichier officiel de sa version (retouche, mauvaise version).
  Une nouvelle bibliothèque embarquée se déclare dans la liste
  `BIBLIOTHEQUES_EMBARQUEES` du script, qui signale les `*.min.*` oubliés.

Code de sortie : `0` tout est à jour, `1` au moins une mise à jour, `2` une
source n'a pas répondu (relancer : Docker Hub refuse parfois les requêtes
trop rapprochées). `--json` donne une sortie exploitable par un outil.

Appliquer une mise à jour, sur une branche `feature/*` :

1. Modifier la version, et mettre à jour le commentaire qui la justifie
   s'il cite la version (date de vérification, changements notables).
2. Paquet Python ou image `python` : `scripts/verifier.sh` (reconstruit
   l'image et lance toute la vérification).

   Image d'un autre service : `docker compose pull <service>`.
   Bibliothèque front : remplacer le fichier par celui de la distribution
   officielle (le script indique le chemin dans le paquet npm), vérifier les
   pages concernées dans un navigateur.
3. Merge request, puis déploiement (voir « Déployer » ; image d'un autre
   service : `docker compose up -d <service>`, ou
   `docker compose up -d --force-recreate --no-deps <service>` si le
   conteneur n'est pas recréé malgré la nouvelle image).

## Sauvegarde et restauration

Sauvegardes automatiques quotidiennes de la base `qvq` (service `db_backup`,
voir `docs/architecture.md`) : rotation 7 quotidiennes / 4 hebdomadaires / 6
mensuelles, stockées dans le volume Docker `db_backups` (local à cette
machine, pas de copie hors-site à ce stade).

```bash
# Lister les sauvegardes disponibles
docker compose exec db_backup ls -la /backups/daily /backups/weekly /backups/monthly

# Forcer une sauvegarde immédiate (sans attendre l'exécution quotidienne)
docker compose exec db_backup /backup.sh
```

### Tester une restauration (sans toucher aux données de production)

À faire périodiquement : une sauvegarde qu'on n'a jamais essayé de restaurer
n'est pas fiable.

```bash
# 1. Base de test dédiée + extension postgis (par le superuser "postgres" :
#    "qvq" n'a pas le droit de créer l'extension elle-même, voir
#    docs/architecture.md, "Séparation des rôles PostgreSQL")
docker compose exec db psql -U postgres -c "CREATE DATABASE qvq_restore_test OWNER qvq;"
docker compose exec db psql -U postgres -d qvq_restore_test -c "CREATE EXTENSION IF NOT EXISTS postgis;"

# 2. Restauration du dump le plus récent (rôle applicatif "qvq")
docker compose exec db_backup gunzip -c /backups/daily/qvq-latest.sql.gz \
  | docker compose exec -T db psql -U qvq -d qvq_restore_test

# 3. Vérifier (ex: comparer un count() à la base de prod), puis nettoyer
docker compose exec db psql -U postgres -c "DROP DATABASE qvq_restore_test;"
```

À l'étape 2, deux erreurs sont **attendues et sans conséquence** (vérifié :
les données applicatives et les géométries de circonscriptions sont
restaurées à l'identique malgré elles) — le dump inclut des objets internes
à l'extension postgis, dont `qvq` n'est pas propriétaire :
`ERROR: must be owner of extension postgis` et
`ERROR: permission denied for table spatial_ref_sys`. Cette dernière est déjà
repeuplée par `CREATE EXTENSION postgis` à l'étape 1, la restauration du
dump n'a donc rien à y ajouter.

### Restauration réelle (sinistre : base de prod corrompue/perdue)

**Écrase les données actuelles de `qvq`** — vérifier d'abord qu'on restaure
bien le fichier voulu (`docker compose exec db_backup ls -la /backups/...`).

```bash
docker compose stop web worker beat
docker compose exec db psql -U postgres -c "DROP DATABASE qvq;"
docker compose exec db psql -U postgres -c "CREATE DATABASE qvq OWNER qvq;"
docker compose exec db psql -U postgres -d qvq -c "CREATE EXTENSION IF NOT EXISTS postgis;"
docker compose exec db_backup gunzip -c /backups/daily/qvq-latest.sql.gz \
  | docker compose exec -T db psql -U qvq -d qvq
docker compose start web worker beat
```

## État du projet

Fonctionnel de bout en bout pour l'Assemblée nationale, le Sénat **et** le
Parlement européen (élus français) : modèles, API REST en lecture seule
documentée, admin, front-end server-rendered (Django templates + htmx),
Docker Compose, sauvegardes automatiques planifiées de la base (voir
"Sauvegarde et restauration" ci-dessus), et connecteurs d'import open data
réels pour les trois chambres (`backend/integrations/assemblee_nationale.py`,
`backend/integrations/senat.py` et `backend/integrations/
parlement_europeen.py` + tâches Celery, voir `docs/architecture.md`),
législatures/sessions antérieures incluses : AN depuis la 14e législature
(juillet 2012), Sénat depuis la session 2006-2007, Parlement européen sur la
10e mandature (depuis juillet 2024) — voir la section
"Législatures/sessions antérieures (historique)" ci-dessus. Volontairement,
cette documentation ne donne pas de volumes chiffrés (nombre d'élus, de
scrutins, de votes...) : ils évoluent à chaque import et seraient vite
faux — les compter directement en base (admin, `manage.py shell`) ou via
l'API. La couverture des votes de la 14e est incomplète pour les votes de
bloc majoritaires, limite de source assumée (voir ci-dessus). Les scrutins sont aussi
regroupés par loi (dossier législatif) quand la source le permet — pour
naviguer par texte de loi plutôt que scrutin par scrutin (voir `/lois/`),
avec un résumé par loi (vote sur l'ensemble, mesures phares) dérivé
mécaniquement des votes réels, et pour les scrutins-amendements AN
(17e législature uniquement, voir ci-dessous), l'exposé
sommaire officiel de leur auteur. Recherche d'élus par circonscription (adresse ou carte, avec les contours
des circonscriptions affichés sur la carte, voir `/circonscriptions/`,
titrée "Trouver mes élus") disponible pour les 577 circonscriptions : par
adresse ou carte en métropole, en Corse et dans tout l'outre-mer, par pays
de résidence pour les Français établis hors de France — voir
`docs/architecture.md`, "Recherche d'élus par circonscription", et la
section "Circonscriptions (recherche par adresse/carte)" ci-dessus pour
l'import initial requis. Les listes du front (`/elus/`, fiche élu, fiche
parti, `/partis/`) distinguent élus et partis actuellement en fonction des
anciens (`Elu.mandat_en_cours`) — voir `docs/architecture.md`, "Distinction
élus/partis actuels vs anciens".

**Élus territoriaux** (maires, conseillers municipaux/EPCI/départementaux/
régionaux) couverts depuis le Répertoire National des Élus (RNE, Ministère
de l'Intérieur) via `apps.elus_territoriaux` — voir `docs/architecture.md`,
"Élus territoriaux". Coordonnées de contact de la collectivité de rattachement (mairie/EPCI/conseil
départemental/régional, jamais nominatives par élu — limitation de source)
importées depuis l'Annuaire de l'administration (DILA)
(`CollectiviteTerritoriale`, à laquelle la quasi-totalité des élus
territoriaux est rattachée) — voir `docs/architecture.md`, "Contact des élus
territoriaux". "Trouver mes
élus" (`/circonscriptions/`) et la liste `/elus/` (filtre "Échelon")
couvrent désormais aussi bien les élus nationaux/européens que territoriaux.
Le RNE ne fournit ni date de fin de mandat ni parti ni position de vote pour
ces élus (aucune source ouverte ne couvre les délibérations des conseils
municipaux/départementaux/régionaux à ce jour) — voir "Reste à faire"
ci-dessous.

**Reste à faire** avant une mise en production :
- Historique : l'AN ne remonte pas avant la 14e législature (la 13e est
  absente de l'open data de l'AN), le Sénat pas avant la session 2006-2007
  (sessions antérieures non publiées par senat.fr). Limites de source, pas un
  chantier en cours.
- **Couverture Loi/RoleLoi partielle pour les 14e/15e/16e législatures AN** :
  la source ne porte pas l'annotation directe de rattachement à un dossier
  législatif pour ces législatures, contrairement à la 17e — un mécanisme
  complémentaire (voir "Rattachement scrutin/dossier via voteRef" ci-dessus)
  couvre désormais une partie des scrutins de décision finale, mais pas les
  votes d'article/amendement. Limite de la source, pas un bug ; couverture
  réelle mais incomplète, pas 100 %.
- Exposés sommaires d'amendements non importés pour les 14e/15e/16e
  législatures AN : la 14e utilise un autre schéma (exclue) ; pour les
  15e/16e, les archives amendements sont servies tronquées par la source
  (constaté le 2026-10-11). Dès qu'elles seront de nouveau complètes, lancer
  `importer_exposes_sommaires_legislatures_anterieures()`.
- Parlement européen : seuls les eurodéputés français sont importés, donc les
  décomptes d'un scrutin européen (pour/contre, répartition par parti) ne
  couvrent qu'une partie de l'hémicycle — le site le précise sur les fiches.
  Chantier : importer aussi les eurodéputés des autres États membres pour une
  lecture complète des votes. Groupe politique européen des élus non importé
  non plus.
- Aucune position de vote pour les élus territoriaux (RNE = identité et
  mandat uniquement, pas les délibérations des conseils) : limitation de
  source assumée, pas un chantier en cours — voir `docs/architecture.md`,
  "Élus territoriaux".
- Statistiques de suivi d'usage des utilisateurs (ex : pages/scrutins les
  plus consultés, provenance du trafic) : non implémentées. À concevoir en
  cohérence avec le choix délibéré d'une API publique sans authentification
  ni compte utilisateur (voir "Apps métier" dans `CLAUDE.md`) — privilégier
  une solution respectueuse de la vie privée (pas de tracking cross-site),
  cohérente avec la nature de site de transparence citoyenne du projet.
