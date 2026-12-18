# CLAUDE.md

Conventions de contribution pour le projet "Qui Vote Quoi", à respecter par tout
contributeur (humain ou agent) modifiant ce dépôt.

## Contexte du projet

Site citoyen de transparence de la vie politique : affiche les positions de vote des
élus (députés, sénateurs, eurodéputés) et de leurs partis sur les scrutins
parlementaires, ainsi que les élus territoriaux. Les données sont importées des
jeux open data de l'Assemblée nationale, du Sénat, du Parlement européen et du
Répertoire national des élus (voir `docs/architecture.md`).

## Stack

- Backend : Django 5.2 LTS + Django REST Framework, API documentée via
  drf-spectacular (`/api/docs/`)
- Base de données : PostgreSQL 18
- Tâches asynchrones : Celery + Celery Beat, broker Redis
- Environnement : Docker Compose (`db`, `redis`, `web`, `worker`, `beat`)

## Workflow Git

Le projet a plusieurs contributeurs (humains et agents) : plus de développement
solo directement sur `main`.

- `main` : état stable de l'environnement de développement. **Aucun commit n'y
  est poussé directement** — le dernier commit direct sur `main` est celui qui
  introduit cette règle.
- `feature/<nom-de-la-fonctionnalité>` : toute contribution (humaine ou agent)
  se fait sur une branche `feature/*` créée depuis `main` à jour, puis intégrée
  via une merge request.
- Toute nouvelle tâche démarre donc par la création d'une branche `feature/*`
  dédiée ; ne jamais commit/push directement sur `main` à partir de maintenant,
  y compris pour un correctif mineur.

## Documentation du code (obligatoire)

Ces conventions s'appliquent à tout code ajouté ou modifié dans ce dépôt.

### Règle générale : peu de commentaires, seulement le pourquoi

- **Commenter peu.** La docstring d'une fonction ou d'une classe suffit le plus
  souvent ; un commentaire dans le code ne se justifie que là où la logique
  n'est pas évidente à la lecture. Ne pas paraphraser le code.
- **Un commentaire explique le pourquoi**, jamais l'historique : pas de date,
  pas de « signalé par l'utilisateur », pas de récit de bug ni de « avant, on
  faisait… ». L'historique va dans les messages de commit, où il reste daté et
  relié au changement qu'il explique.
- **Pas de chiffre en dur qui dériverait avec les données** (nombre d'élus, de
  scrutins, durée mesurée, taille d'archive…) : comme dans la documentation
  (voir « Documentation projet »), il devient faux sans que personne ne s'en
  aperçoive. Une constante du code ou une borne de la source (« trois
  caractères minimum », « législatures 14 à 17 ») reste bienvenue.
- Les conventions ci-dessous (modèles, tâches Celery, Docker) précisent ce que
  le pourquoi doit couvrir dans ces cas-là ; elles ne demandent pas plus de
  texte.

### Modèles Django

- Chaque classe de modèle a une docstring expliquant son **rôle métier** (pas sa
  structure technique, que le code montre déjà) : pourquoi ce modèle existe, quel
  problème il résout.
- Tout champ dont l'utilité n'est pas évidente à la lecture (contrainte
  d'unicité utilisée comme clé de rapprochement, champ nullable dont le `null`
  a un sens métier précis, choix de dénormalisation...) porte un commentaire
  expliquant le "pourquoi".
- Ne pas commenter ce qui est déjà lisible dans le code (`# nom de l'élu` au-dessus
  de `nom = models.CharField(...)` n'apporte rien).

### Templates Django

- Un commentaire de template sur **plusieurs lignes** s'écrit
  `{% comment %}...{% endcomment %}`, jamais `{# ... #}` : le lexer de Django
  n'a pas d'option DOTALL, donc un `{# ... #}` qui s'étend sur plusieurs
  lignes n'est pas reconnu et se retrouve **affiché tel quel dans la page**
  (vérifié en exécution : `Lexer('{# a\nb #}').tokenize()` renvoie du texte).
  Le `{# ... #}` sur une seule ligne reste bien sûr correct.

### Tâches Celery

Chaque tâche (`@shared_task`) a une docstring qui précise explicitement :

1. **Déclenchement** : planifiée via Celery Beat (et dans quel cas/fréquence), ou
   déclenchée manuellement (admin, shell, appel depuis une vue) ?
2. **Effets de bord** : écritures en base (quels modèles, upsert ou suppression ?),
   appels réseau (vers quelle source ?).
3. **Politique de retry** : nombre de tentatives, délai, quelles erreurs sont
   retentées vs. lesquelles doivent remonter immédiatement.

Voir `backend/apps/elus/tasks.py` pour un exemple de référence (tâche stub, mais
docstring complète selon cette convention).

Exclusivité, limites de durée et alerte d'échec sont communes à toutes les
tâches (`config/taches.py`, `config/alertes.py`) : rien à ajouter par tâche,
sauf un import historique plus long que 3 h, qui prend
`**DUREE_IMPORT_HISTORIQUE` dans son `@shared_task`.

### Docker

Les `Dockerfile` et `docker-compose.yml` sont commentés sur le **pourquoi** de
chaque choix (pourquoi cette image de base, pourquoi ce point de montage, pourquoi
cet ordre de couches...), pas sur le "quoi" que la commande Docker exprime déjà.
Exemple à éviter : `# installe les dépendances` au-dessus de `RUN pip install`.
Exemple attendu : voir les commentaires existants dans `backend/Dockerfile` et
`docker-compose.yml`.

Le site sert le code de l'**image** (`docker-compose.yml`, sans montage du
code) : une modification n'atteint la production qu'après reconstruction de
l'image (README, « Déployer »). Ne jamais remonter `./backend` dans
`docker-compose.yml` ; le montage du code est réservé à
`docker-compose.dev.yml`, activé par `COMPOSE_FILE` sur un serveur de dev.

### Documentation projet

- `README.md` : instructions d'installation qui doivent rester exécutables telles
  quelles (toute commande qui change doit être répercutée ici).
- Pas de volumes chiffrés (nombre d'élus, de scrutins, de votes, de lois...)
  dans la documentation : ils changent à chaque import et deviennent faux sans
  que personne ne s'en aperçoive. Décrire la couverture par ses bornes
  (législatures, sessions, territoires), et compter en base au besoin.
- `docs/architecture.md` : schéma du modèle de données et choix d'architecture
  structurants. À mettre à jour si un choix documenté ici est remis en cause
  (ex: abandon de Celery, changement de mécanisme de secrets).

## Vérification avant merge request

`scripts/verifier.sh` doit finir sur « Tout est vert. » avant toute merge
request : flake8, migrations manquantes, tests contre une base PostGIS
jetable, `collectstatic` — la même vérification que la CI (`.gitlab-ci.yml`,
via `backend/scripts/verifications.sh`). Voir le README.

`flake8` (configuration : `backend/.flake8`) ne contrôle que les erreurs
pyflakes (`F` : imports inutilisés, noms non définis, variables jamais lues).
Pas de formateur imposé (black a été retiré, jamais appliqué au
code) ni de règle de style : suivre le style du code environnant, et ne pas
reformater du code qu'on ne modifie pas, pour garder des MR lisibles.

## Secrets

- `SECRET_KEY` (Django) et `POSTGRES_PASSWORD` ne sont **jamais** committés, ni
  passés en variable d'environnement en clair dans `docker-compose.yml`.
- Ils sont lus via la convention `<NOM>_FILE` : le contenu du fichier pointé par
  `<NOM>_FILE` prime, avec repli sur `<NOM>` en clair (confort dev hors conteneur).
  Voir `backend/config/settings.py:get_secret()`.
- Toute nouvelle donnée sensible ajoutée au projet doit suivre la même convention,
  pas une variable d'environnement en clair.
- Les vrais fichiers de secrets vivent dans `secrets/*.txt` (gitignorés) ; seuls les
  `secrets/*.txt.example` (gabarits, valeurs factices) sont versionnés.
- PostgreSQL a deux rôles distincts, deux secrets distincts : `postgres`
  (superuser du cluster, `secrets/postgres_password.txt`) et `qvq` (rôle
  applicatif, propriétaire de la seule base `qvq`, `secrets/qvq_db_password.txt`).
  L'application (Django/Celery/pgAdmin) se connecte **toujours** avec `qvq`,
  jamais avec `postgres` — voir `docs/architecture.md`, "Séparation des rôles
  PostgreSQL". Ne jamais revenir à `POSTGRES_USER=qvq` sur le service `db` (ça
  ferait de `qvq` le superuser du cluster).

## Migrations

Les migrations Django (`backend/apps/*/migrations/*.py`) sont **versionnées** dans
git : elles font partie du code, garantissent un schéma de base reproductible entre
développeurs et environnements. Ne jamais les ajouter au `.gitignore`, ne jamais les
supprimer/squasher sans concertation explicite.

## Schéma de la base de données

`docs/modele-donnees.md` contient le diagramme UML (entité-relation, format
Mermaid) du schéma de base de données dans son état actuel. Toute migration
qui modifie un modèle (nouveau champ, nouvelle table, nouvelle relation,
suppression) **doit s'accompagner d'une mise à jour de ce diagramme dans la
même merge request** — un schéma documenté qui dérive silencieusement du
schéma réel induit en erreur plutôt que d'aider.

## Apps métier

Chaque app dans `backend/apps/` suit la même structure : `models.py`,
`serializers.py`, `views.py` (ReadOnlyModelViewSet), `urls.py` (routeur DRF monté
sous `/api/<nom_app>/`), `admin.py`, `tasks.py`. Respecter ce gabarit pour toute
nouvelle app plutôt que d'introduire une structure différente.

L'API est **publique et en lecture seule** (pas d'authentification, pas
d'endpoints d'écriture) : c'est un choix délibéré du projet (données de
transparence publique), pas un oubli. Toute future fonctionnalité d'écriture
(ex: back-office de correction de données) doit être un endpoint explicitement
protégé, distinct de l'API publique existante.

## Front-end (`apps.site`)

`backend/apps/site` est une **exception délibérée** au gabarit ci-dessus : c'est
l'app front-end (templates server-rendered), pas une app API — elle ne possède pas
de modèles propres (elle lit ceux de `elus`/`partis`/`scrutins`/`votes`), donc pas
de `serializers.py`/`admin.py`/`tasks.py`. Ses vues sont des `ListView`/`DetailView`
Django classiques, ses templates vivent sous `site/templates/site/`.

Choix structurants :

- **Rendu serveur (templates Django) plutôt qu'une SPA** : le site expose des
  contenus publics dont le référencement (SEO) compte — le HTML est complet dès la
  réponse serveur, pas de JS obligatoire pour indexer le contenu. Voir
  `docs/architecture.md`.
- **URLs à base de slugs** (`Elu.slug`, `Parti.slug`, `Scrutin.slug`, générés
  automatiquement dans `save()`, jamais recalculés après création) plutôt que des
  identifiants numériques : meilleures pour le SEO et la lisibilité.
- **htmx pour l'interactivité ponctuelle**, pas de framework JS avec étape de
  build : un seul fichier vendored (`apps/site/static/site/js/htmx.min.js`), pas de
  npm/webpack dans ce projet.
- **Alpine.js vendored** (`apps/site/static/site/js/alpine.min.js`, sans build) pour
  les comportements purement locaux que htmx ne sait pas faire (aujourd'hui : le
  sélecteur de thème du pied de page). Un nouveau besoin local passe par là plutôt
  que par du JS maison dispersé dans les templates.
- **Attributs htmx et Alpine préfixés `data-`** : `data-hx-get`,
  `data-x-data`, `data-x-on:click`, `data-x-bind:hidden`… (jamais `hx-get`,
  `x-data`, `@click`, `:hidden`). Seuls les `data-*` sont du HTML valide
  (RGAA 8.2, `docs/audit-rgaa.md`) ; htmx les lit nativement, Alpine via
  `site/js/alpine-prefixe.js`.
- **Pagination via htmx**, pas rechargement de page : les liens
  « Précédent/Suivant » sont boostés par l'attribut `data-hx-boost` posé sur le
  `<nav class="pagination-liste">` (voir `_elu_liste_fragment.html`). Le `href`
  reste une URL complète et fonctionnelle sans JavaScript : le remplacer par un
  `data-hx-get` supprimerait ce filet.
- **Thème clair/sombre** : ne jamais figer `data-theme` dans `base.html` — sans
  cet attribut, Pico suit la préférence du système ; `site/js/theme.js` ne le pose
  que pour un choix explicite du visiteur. Toute couleur/token de `custom.css`
  doit donc exister dans les deux variantes (`:root:not([data-theme="dark"])` et
  `:root[data-theme="dark"]`), contrastes recalculés et commentés à chaque ajout.
- **Pico.css (variante classless) vendored**, pas de CDN externe ni de classes CSS à
  écrire pour un rendu correct sur du HTML sémantique standard.
- **WhiteNoise** sert les statiques directement depuis Django (pas de service nginx
  séparé) — voir `docs/architecture.md` pour le détail dev vs prod.

Ne pas ajouter de dépendance frontend nécessitant un pipeline de build (npm, React,
Vite...) sans en rediscuter : c'est un choix architectural assumé, pas un oubli.

Tests : `SimpleTestCase` + ORM simulé pour la logique Python, `TestCase` sur
une vraie base dès qu'un comportement dépend de la sémantique SQL (NULL,
sous-requêtes, agrégats sur jointures — voir `apps/site/test_base_reelle.py`).
Les `TestCase` tournent sur la base PostGIS jetable de `scripts/verifier.sh`
ou de la CI, jamais contre la pile, sous un rôle `qvq` aux droits de la
production (ni superuser ni `CREATEDB`, cf. `docs/architecture.md`, "Tests").
Ce qu'une migration ne peut pas créer sous ce rôle (extension non
« trusted », fonction en C) va dans `backend/scripts/prerequis_superuser.sql`,
à appliquer à la main sur la base en service avant le merge (README).

## Connecteurs d'import open data (`backend/integrations/`)

`backend/integrations/` est un package Python "plat" (pas une app Django, pas de
modèles) regroupant le code qui sait parler à une source open data externe
(actuellement `assemblee_nationale.py` ; un futur `senat.py` suivrait le même
principe). Raison de ce package séparé plutôt que du code dupliqué dans chaque
`apps/*/tasks.py` : plusieurs tâches Celery de plusieurs apps consomment
exactement la même source (ex: `apps.elus.tasks` et `apps.partis.tasks`
téléchargent la même archive AN) — centraliser le format d'URL et les
particularités de la source (voir `docs/architecture.md`) évite de le réimplémenter
à chaque app.

Convention à respecter pour tout nouveau connecteur :

- Le module `integrations/<source>.py` ne connaît que le format de la source
  (URLs, parsing, normalisation) — il ne dépend d'aucun modèle Django et ne fait
  aucun accès base de données.
- Chaque `apps/<app>/tasks.py` qui consomme une source expose une fonction de
  mapping **pure** (ex: `elu_depuis_acteur`, `scrutin_depuis_source`) séparée de
  la tâche `@shared_task` elle-même : la fonction pure transforme un dict source
  en `(clé, defaults)` prêt pour un upsert, sans toucher au réseau ni à l'ORM —
  c'est elle qu'on teste unitairement avec une fixture, pas la tâche entière.
- Un import dont le volume dépasse quelques milliers de lignes (ex: les votes,
  potentiellement plusieurs millions de lignes pour une législature) doit utiliser
  un upsert en masse (`bulk_create(update_conflicts=True, ...)` par lots), pas
  `update_or_create` ligne par ligne — voir `apps/votes/tasks.py`.
- Une grosse archive source (ex: l'archive "amendements" de l'AN, ~300 Mo)
  se télécharge en flux vers un fichier temporaire, jamais entièrement en
  mémoire, et seulement quand il y a quelque chose à y chercher — voir
  `integrations/assemblee_nationale.py:iter_amendements()` et
  `apps/scrutins/tasks/exposes.py:importer_exposes_sommaires_depuis_source`. Les
  requêtes HTTP Range ciblées (`remotezip`) ont été essayées puis abandonnées
  sur cette source : coupures fréquentes, alors que le téléchargement complet
  passait sans erreur (voir `docs/architecture.md`).
