# Architecture

## Modèle de données

Voir `docs/modele-donnees.md` pour le diagramme UML (entité-relation) complet
et à jour du schéma de base de données, ainsi que les points structurants qui
l'accompagnent. Fichier séparé pour rester la seule source de vérité du
schéma (voir `CLAUDE.md`, "Schéma de la base de données" — tenu à jour à
chaque migration de modèle).

Voir "Auteurs et rapporteurs de lois" ci-dessous pour le détail des deux
connecteurs qui alimentent `RoleLoi` et leurs limites de couverture
respectives.

## Le front-end : rendu serveur (Django + htmx) plutôt qu'une SPA

Le site est consulté par des citoyens qui arrivent en général depuis une recherche
("comment a voté [nom d'un élu]") : le référencement (SEO) est donc un critère de
premier ordre, pas un détail. `apps.site` (voir `CLAUDE.md`) sert des pages HTML
complètes générées côté serveur (templates Django classiques), plutôt qu'une SPA
(React/Vue) consommant l'API DRF existante :

- **SEO par défaut** : le HTML renvoyé au premier chargement contient déjà tout le
  contenu (nom de l'élu, ses votes...). Une SPA pure renverrait une coquille vide
  remplie en JS après coup — certains robots d'indexation l'exécutent mal, ce qui
  dégraderait le référencement sauf à ajouter du SSR/prerendering (complexité
  supplémentaire qu'on évite ici).
- **Pas de pipeline de build séparé** : `apps.site` vit dans le même conteneur
  `web` que l'API, pas de `npm install`/webpack/Vite, pas de service front à
  déployer et versionner séparément, pas de CORS à configurer.
- **htmx pour l'interactivité qui le justifie** (filtrer une liste par chambre,
  chercher un élu par nom/prénom ou une loi par titre, **changer de page dans
  une liste** sans recharger toute la page — voir
  `EluListView`/`LoiListView.get_template_names` et les fragments
  `_elu_liste_fragment.html`/`_loi_liste_fragment.html`), vendored en un seul
  fichier JS, sans build ni dépendance npm. La pagination est un simple
  `data-hx-boost` sur le `<nav class="pagination-liste">` : les liens gardent leur
  `href` complet (donc utilisables sans JavaScript) et la vue renvoie le même
  fragment que pour un filtre, grâce à la détection de `HX-Request`.
- **Alpine.js vendored** (`static/site/js/alpine.min.js`) pour ce que htmx ne
  sait pas faire — comportement purement local, sans échange avec le serveur.
  Aujourd'hui : le sélecteur de thème du pied de page. Même contrainte que htmx
  (un fichier servi tel quel par WhiteNoise, pas de build) ; on ne l'ajoute pas
  pour un seul besoin trivial sans scripting à la main.
- **Pico.css (variante *classless*) vendored** : stylise le HTML sémantique
  standard (`nav`, `table`, `article`...) sans avoir à écrire de classes CSS,
  suffisant pour un rendu propre sans investissement design.

Contrepartie assumée : moins de richesse interactive "temps réel" qu'une vraie SPA
(filtres/tris combinés côté client, par exemple). Si le besoin d'interactivité
grandit fortement, réévaluer vers une SPA consommant l'API DRF existante restera
possible — l'API publique ne dépend pas du choix de rendu du front actuel.

### Référencement : plan du site, robots.txt, URL canonique

Le rendu serveur ne suffit pas à être trouvé : encore faut-il que les robots
découvrent les fiches et ne gaspillent pas leur passage sur des doublons.

- **`/sitemap.xml`** (`apps/site/sitemaps.py`) : index de sections (pages
  principales, élus, partis, lois, scrutins, élus territoriaux), chacune
  découpée par Django en fichiers de 10 000 URL (le protocole en permet
  50 000, mais le rendu XML d'un tel fichier bloquait un worker plus d'une
  seconde).
  Sans lui, une fiche n'est trouvée qu'en suivant les listes paginées et
  filtrées : les fiches anciennes ou peu liées restaient hors d'atteinte. Pas
  de `lastmod` : aucun modèle ne date sa dernière modification, et une date
  approximative tromperait le robot. Pas de cache : le plan ne lit que les
  slugs, et le cache du projet ne met jamais de page entière en cache (voir
  « Cache applicatif »).
- **`/robots.txt`** (`apps.site.views.referencement.robots_txt`) : tout est indexable sauf
  l'admin, l'API (données JSON, pas des pages) et les fragments htmx de la
  recherche par circonscription, appelés avec des coordonnées en nombre
  infini. Il désigne le plan du site par son URL absolue.
- **`<link rel="canonical">`** dans `base.html`
  (`apps/site/context_processors.py`) : le chemin seul, plus `?page=N`
  au-delà de la première page. Les filtres et la recherche sont retirés (des
  variantes à l'infini d'une même liste), le numéro de page est gardé (chaque
  page montre d'autres fiches ; la ramener à la page 1 ferait ignorer celles
  qu'elle seule contient).

Les URL absolues (plan, robots, canonique) prennent l'hôte et le schéma de la
requête : derrière Caddy, `USE_X_FORWARDED_HOST` et `SECURE_PROXY_SSL_HEADER`
les rendent en `https://<domaine>`, sans domaine écrit en dur.

### Thème clair / sombre : une seule décision, portée par `data-theme`

Le site propose trois réglages (automatique / clair / sombre), portés par
l'attribut `data-theme` du `<html>`, appliqué par `static/site/js/theme.js`
chargé **dans le `<head>`** (donc avant la première peinture : pas de
clignotement) :

- **« Clair »/`data-theme="light"`** et **« Sombre »/`data-theme="dark"`** : choix
  explicite du visiteur, mémorisé en `localStorage`.
- **« Automatique »** : le thème du système, résolu **en JavaScript**
  (`matchMedia("(prefers-color-scheme: dark)")`), jamais par un
  `@media` en CSS. Raison : la palette claire du site surcharge les variables
  `--pico-*` de Pico avec une spécificité égale et une feuille chargée plus tard,
  elle l'emportait donc sur la règle sombre de Pico (elle ne vise que
  `:root:not([data-theme])`) : en mode auto sous un système sombre, le site
  restait à fond clair avec les formulaires sombres. Dupliquer la liste des
  tokens sombres pour couvrir les deux chemins aurait été l'autre option — la
  résolution JS évite d'avoir deux listes à tenir à jour. Un `change` sur la
  media query met à jour la page sans rechargement en mode auto.
- **Sans JavaScript** : l'attribut reste absent, donc la palette claire
  s'applique (`:root:not([data-theme="dark"])`) — l'apparence historique du site.

Conséquence pour le CSS : `custom.css` ne contient que deux blocs de tokens,
`:root:not([data-theme="dark"])` (clair) et `:root[data-theme="dark"]` (sombre).
**Toute couleur ajoutée doit exister dans les deux**, contrastes recalculés
(luminance relative WCAG 2.x) et commentés dans le fichier — le fond sombre
`#121a1e` et le fond d'encart `#1b262c` servent de références pour la variante
sombre, `#F4F6F5`/`#DCE6ED` pour la claire.

Deux tokens portent l'**encre posée sur un aplat d'accent**, et méritent une
mention parce que leur oubli ne se voit qu'en thème sombre : le fond d'accent
sombre du site est un bleu **clair** (`#a9c9e8`), alors que Pico suppose un
fond soutenu et écrit donc ses boutons en blanc. D'où `--qvq-sur-accent`
(notre encre, pour nos propres aplats comme la puce d'échelon active) et
`--pico-primary-inverse` (celui que Pico donne au texte de ses boutons), tous
deux définis dans les deux thèmes : sans eux, les boutons du site étaient
blancs sur bleu clair (1,6:1), illisibles. `--pico-primary-hover` sert en
outre au texte des boutons **et** à la couleur des liens au survol : on ne le
redéfinit donc pas, et c'est une règle ciblée sur `button:is(:hover, …)` qui
aligne le texte du bouton sur l'encre d'accent.

Limite **revenue** avec MapLibre (2026-10-03) : les tuiles raster de l'IGN
n'existent qu'en version claire, et la carte ne peut plus être assombrie. La
version Leaflet inversait le seul calque de tuiles (`.leaflet-tile-pane`), les
contours et le marqueur étant dessinés au-dessus ; MapLibre rend fond **et**
contours dans un unique canvas, donc inverser le canvas inverserait aussi les
couleurs politiques des territoires — exactement ce que la carte doit montrer
fidèlement. Une carte claire vaut mieux que des couleurs de parti fausses.
Un fond vectoriel, qui existe en palette sombre, lèverait la limite (voir la
section carte plus bas).

### Tests : une base PostGIS jetable, jamais celle de production

Les tests tournent contre une base PostGIS **jetable** : celle que lance
`scripts/verifier.sh` (conteneur neuf sur un réseau Docker dédié, détruit en
fin de script) ou le service `db` du job de CI.

**Migrations et tests tournent avec les droits de la production.** Jusqu'au
2026-10-12, ils tournaient en superuser : une migration qui exigeait un droit
que `qvq` n'a pas (extension non « trusted », fonction en C) passait les tests
et n'échouait qu'au déploiement. Désormais, le superuser de la base jetable ne
fait que ce que le superuser fait aussi en production — appliquer
`backend/scripts/prerequis_superuser.sql`, source unique également lue par
`docker/postgres/10-init-qvq-role.sh` — et crée la base de test, propriété
d'un rôle `qvq` ni superuser ni `CREATEDB`
(`backend/scripts/preparer_base_test.py`). `manage.py test --keepdb` réutilise
cette base au lieu de la créer, ce que `qvq` ne pourrait pas faire. En CI, le
service PostGIS reçoit ses propres `POSTGRES_USER`/`POSTGRES_PASSWORD` : sans
cela, GitLab lui transmettrait ceux du job et il ferait de `qvq` son
superuser. Les
réglages de test (`config/settings_test.py`, choisis par `manage.py` pour la
commande `test`) mettent le cache en mémoire : un test ne touche jamais le
Redis de production.

La plupart des tests restent des `SimpleTestCase` avec l'ORM simulé
(`backend/apps/site/tests.py` : règles de filtrage, garde-fou "pas de
requête sur les élus locaux sans lieu", choix du gabarit fragment selon
`HX-Request`) : rapides, et suffisants pour la logique Python. Les
`TestCase` (`apps/site/test_base_reelle.py`) couvrent ce qu'une simulation
ne voit pas — sémantique SQL des NULL, sous-requêtes corrélées, agrégats
sur jointures —, la source de plusieurs bugs passés. `apps/site/
test_gabarits.py` compile tous les gabarits et refuse un `{# ... #}` sur
plusieurs lignes (affiché tel quel par Django).

### Vérification avant merge et CI

`scripts/verifier.sh` (local) et `.gitlab-ci.yml` (CI) exécutent le même
script dans l'image applicative, `backend/scripts/verifications.sh` :
flake8, migrations manquantes (`makemigrations --check`), tests, puis
`collectstatic` sur une copie propre avec le stockage manifest de production
(un JS vendored dont la sourcemap manque n'échoue qu'à cette étape). La CI
vérifie l'image construite pour le commit, celle qui sera déployée.

Le pipeline construit l'image (avec le commit dans l'étiquette OCI
`org.opencontainers.image.revision`) et la vérifie, pour chaque branche et
chaque merge request. Il ne publie ni ne déploie rien.

**Déploiement automatique, construit sur le serveur** : à chaque avance de
`origin/main`, le serveur se déploie lui-même. La crontab d'un compte dédié
`gitlab` lance toutes les 5 minutes `deploiement/qvq-deploiement`, qui
récupère `main` en SSH et, si ce commit n'est pas celui en service (lu dans
l'étiquette `revision` de l'image en service) : le vérifie avec
`scripts/verifier.sh` dans un worktree temporaire, sans toucher au checkout
en service ; s'il est vert, avance le checkout, construit l'image, passe les
migrations avec elle puis relance tous les services sauf `db` (Compose ne
recrée que ceux dont la configuration ou le tag a changé). `db` n'est jamais
recréé sans surveillance, pas même en tant que dépendance (`--no-deps`) : un
tag d'une autre version majeure de PostgreSQL ne sait pas lire les données
existantes. **Pas de déploiement pendant une tâche Celery** : relancer
`worker` la tuerait (Docker n'accorde que 10 s à l'arrêt propre, et une tâche
déjà prise n'est pas rejouée, faute d'`acks_late`), et un import de plusieurs
heures serait perdu jusqu'à sa prochaine planification. Le script interroge
le worker (`celery inspect active`) avant la vérification et juste avant de
toucher au checkout ; s'il travaille, le déploiement est reporté au passage
suivant, sans être noté comme un échec. Un worker arrêté ou muet ne bloque
pas : il n'exécute rien à protéger, et le déploiement est ce qui le relance.
Un merge pendant les imports de nuit attend donc leur fin. Un commit en
échec n'est pas déployé et n'est pas revérifié toutes les 5 minutes
(`deploiement/.dernier-echec`) : le suivant le remplace. Merger dans `main`
revient donc à déployer, avec la même vérification que la CI. Les décisions
du script sont testées sans Docker (`deploiement/test.sh`, lancé par
`scripts/verifier.sh`).

Pourquoi ce modèle, écarté puis retenu le 2026-10-11 :
- **pas de déploiement poussé par la CI** : le runner est hébergé par une
  association, hors de notre contrôle. Un job qui se connecterait au serveur
  en SSH obligerait à exposer le SSH du serveur sur Internet et à confier une
  clé du serveur à ce tiers (les variables CI, même protégées, sont lisibles
  par les administrateurs du runner). Un compte restreint par `ForceCommand`
  et sudo a été essayé puis retiré pour cette raison ;
- **pas d'image tirée du registre** : l'authentification du registre GitLab
  (`/jwt/auth`) est derrière la protection anti-robots de l'instance, que
  Docker ne sait pas franchir ; l'association ne sera pas sollicitée pour une
  exemption, un changement d'hébergement étant envisagé. Le serveur
  construit donc l'image lui-même, depuis le commit vérifié.

Aucun port entrant ; seul secret du serveur : une deploy key SSH **en
lecture seule** pour `git fetch` (`secrets/deploiement_ssh_ed25519`). La
clé d'hôte du serveur GitLab (`secrets/known_hosts_gitlab`) reste hors de
git, comme tout ce qui décrit l'infrastructure (nom et port du GitLab), et
est vérifiée à la mise en place.

Tout reste dans le dépôt (`deploiement/`, `secrets/`), rien dans `/etc` ni
unité systemd : seule la crontab du compte est hors du dépôt. Le compte
`gitlab` n'a pas de shell de connexion ; membre de `docker` (Compose et
construction, groupe équivalent à root) et du groupe du dépôt, qui est
partagé avec son propriétaire (`deploiement/preparer-depot.sh` : groupe
commun, dossiers en setgid, `core.sharedRepository=group`). Le script
déclare le dépôt sûr pour ses seules commandes git (`-c safe.directory`),
sans configuration écrite dans le compte. Un compte dédié plutôt que celui
des sessions de travail : les déploiements ne dépendent pas d'un compte de
développement, sont identifiables (journal, processus) et se retirent seuls.

**Pas de Docker-in-Docker en CI** : le runner n'est pas privilégié, et c'est
voulu (un runner privilégié donne quasiment root sur son hôte). `docker:dind`
n'y démarre pas (`mount: permission denied`). L'image est donc construite
par **kaniko** (fork maintenu `osscontainertools`, le projet d'origine de
Google étant archivé), sans daemon ni privilèges. buildah a été écarté : il
lui faut un espace de noms utilisateur, que le profil seccomp par défaut de
Docker refuse.

Exception pour la carte : les fragments qui ne lisent pas la base sont
directement rendus par les tests. `CarteHtmlContratTests` vérifie ainsi le
contrat accessible réellement servi (conteneur `role="region"` nommé, région
`role="status"`, fiche de résultat `role="region"` focusable et fermable, champ
de recherche `role="combobox"` dont les `aria-*` pointent vers des id existants,
légende repliable, carte hors gouttière sur la page dédiée, puces d'échelon —
cinq valeurs, régions par défaut, libellé complet pour l'annonce —, repli sans
JavaScript, suggestions en vrais liens), `FichePointLieuTests` que la fiche d'un
point nomme bien le lieu résolu, et `ContoursTerritoiresTests` la logique de
l'endpoint (échelon inconnu, modèle interrogé par échelon, refus des échelons
trop fins pour la vue, simplification adaptée à l'étendue, libellés renvoyés).
Ce que le navigateur fait ensuite — clavier, molette, focus, survol, échange de
niveau — ne peut pas être testé ici : le projet n'a aucun runner JavaScript et
CLAUDE.md interdit d'en introduire un sans rediscussion. Ces comportements
sont donc vérifiés à la main dans un navigateur au développement, et non
protégés par une suite.

### Fichiers statiques : WhiteNoise, pas de nginx séparé

`whitenoise.middleware.WhiteNoiseMiddleware` sert le CSS/JS directement depuis le
processus Django (`backend/config/settings.py`) :

- **En développement** (`DEBUG=True`) : `WHITENOISE_USE_FINDERS=True` fait servir
  les fichiers directement depuis les dossiers `static/` de chaque app, sans
  `collectstatic` — confort de dev (modifier un CSS et recharger suffit).
- **En production** (`DEBUG=False`) : storage
  `whitenoise.storage.CompressedManifestStaticFilesStorage` (compression gzip/br +
  hash dans le nom de fichier pour un cache navigateur long sans risque de servir
  une version périmée). `collectstatic` est lancé **pendant la construction
  de l'image** (`backend/Dockerfile`) : l'image embarque ses statiques, rien à
  collecter au déploiement.

Le même confort s'applique aux gabarits : `TEMPLATES["OPTIONS"]["loaders"]`
désactive le cache de gabarits compilés quand `DEBUG=True` (Django 5 l'active
par défaut même en développement, et le conteneur `web` tourne sous gunicorn,
sans `--reload` : sans cela, modifier un template n'était visible qu'après un
`docker compose restart web`). Le cache reste actif en production.

Pas de service nginx dédié : pour le volume de trafic attendu d'un site de cette
taille, Django+WhiteNoise sert les statiques efficacement sans brique
d'infrastructure supplémentaire à opérer.

Aucune ressource tierce (CDN, police, script) n'est chargée par les pages, y
compris la doc d'API : Swagger UI et Redoc viennent de
`drf-spectacular-sidecar`, servis comme les autres statiques. Seule exception,
les tuiles du fond de carte IGN. Raison et inventaire : `docs/audit-cnil.md`.

La méthode est publiée sur `/comprendre/` (`site/comprendre.html`) : tri par
défaut de chaque liste, règles de calcul (absences déduites, présence,
accord avec le groupe, mesures phares, couleur de la carte) et règles de
neutralité. Ce texte décrit le code : changer un tri par défaut ou un calcul
impose de le mettre à jour dans la même merge request.

La déclaration d'accessibilité est publiée sur `/accessibilite/`
(`site/accessibilite.html`) et annoncée par la mention « Accessibilité : … »
du pied de page. Elle résume la grille RGAA 4.1.2 de `docs/audit-rgaa.md` :
corriger une non-conformité met à jour les trois ensemble.

### Image immuable : le site sert l'image, pas le code de l'hôte

`web`, `worker` et `beat` servent l'image construite depuis `backend/` (même
image pour les trois, `QVQ_IMAGE`), sans montage du code. Jusqu'au
2026-10-11, `./backend` était monté dans les conteneurs : un simple `git
checkout` sur le serveur changeait le site en ligne (gabarits, CSS, JS
immédiatement, Python au redémarrage suivant), d'où l'obligation de
travailler dans des worktrees. Désormais, une modification n'atteint le site
que lorsque l'image en service change : reconstruite par le déploiement
automatique à chaque avance de `main` (voir « Déploiement automatique »), ou à
la main (README, « Déployer »).

- **Deux étapes de construction** (`backend/Dockerfile`) : le compilateur et
  les en-têtes de développement restent dans l'étape `construction` ; l'image
  finale n'a que les bibliothèques d'exécution (GDAL, GEOS, PROJ, libpq) et
  l'environnement virtuel, soit plus de deux fois moins lourde.
- **Utilisateur sans privilèges** (`app`, uid 10001) : une faille applicative
  ne donne pas root dans le conteneur. Les secrets restent en 640/660 sur
  l'hôte et lisibles par leur seul groupe ; ce groupe est donné aux
  conteneurs (`group_add`, `QVQ_SECRETS_GID` dans `.env`, obligatoire)
  plutôt que d'ouvrir les fichiers en lecture à tous les comptes de l'hôte.
- **Serveur de développement** : `docker-compose.dev.yml` remonte le code et
  fait tourner les conteneurs sous le compte propriétaire du checkout. Il ne
  s'active que par `COMPOSE_FILE` dans le `.env` de ce serveur — jamais par
  un `docker-compose.override.yml`, que Compose chargerait tout seul, y
  compris en production.

### Caddy : TLS + reverse proxy public, DDNS OVH

Le site est exposé publiquement en HTTPS via un service `caddy` (voir
`docker-compose.yml`) placé devant `web`, sur le domaine configuré par la
variable d'environnement `CADDY_DOMAIN` (`.env`, jamais commitée — voir
`docker/caddy/Caddyfile`) :

- **Caddy plutôt que nginx+certbot** : obtention et renouvellement automatiques
  des certificats Let's Encrypt sans cron/timer séparé à opérer.
- **Challenge ACME TLS-ALPN-01, pas HTTP-01** : le challenge HTTP-01 est
  désactivé (`disable_http_challenge`, `docker/caddy/Caddyfile`) au profit de
  TLS-ALPN-01, qui obtient/renouvelle le certificat entièrement via une
  connexion TLS sur le port 443 — choix fait initialement pour contourner ce
  qui ressemblait à un port 443 indisponible côté box, qui s'est révélé être
  une redirection de port simplement mal configurée (corrigée le 2026-09-03).
  Conservé tel quel une fois que ça a fonctionné, pas de raison de revenir à
  HTTP-01. Le port 80 est bien redirigé côté box (en plus du 443), mais
  uniquement pour la redirection automatique HTTP->HTTPS de Caddy
  (`http.auto_https`, aucune config Caddyfile requise pour ça) — jamais
  utilisé pour le challenge ACME lui-même.
- **En-tête HSTS posé explicitement** (`header Strict-Transport-Security
  "max-age=31536000"`, `docker/caddy/Caddyfile`) : Caddy ne l'ajoute PAS
  automatiquement pour les sites en TLS automatique (contrairement à une
  hypothèse initiale) — à déclarer soi-même, pas de réglage `SECURE_HSTS_*`
  dupliqué côté Django pour autant (même logique que `SECURE_SSL_REDIRECT`
  ci-dessous : Caddy centralise tout ce qui est TLS/HTTP).
- **Caddy ne sert PAS les fichiers statiques** : WhiteNoise (voir ci-dessus)
  continue de tout servir depuis le processus Django ; Caddy se contente de
  terminer le TLS et de relayer vers `web:8000` sur le réseau interne Docker
  Compose (`reverse_proxy web:8000`, `docker/caddy/Caddyfile`). Le choix "pas
  de nginx séparé" documenté ci-dessus n'est donc pas remis en cause, juste
  étendu par une brique TLS/reverse-proxy en frontal.
- **Compression par Caddy** (`encode zstd gzip`) : ni gunicorn ni Django ne
  compressent le HTML ni le GeoJSON de la carte, envoyés en clair jusqu'ici.
  Les fichiers statiques arrivent déjà précompressés par WhiteNoise (avec
  leur `Content-Encoding`) : Caddy ne les recompresse pas.
- **`web` n'est plus publié que sur `127.0.0.1:8000`** (`docker-compose.yml`) :
  Caddy devient l'unique point d'entrée public, ce qui rend sûr le fait que
  Django fasse confiance à l'en-tête `X-Forwarded-Proto` posé par Caddy
  (`SECURE_PROXY_SSL_HEADER`, `backend/config/settings.py`) — personne d'autre
  ne peut atteindre `web` directement pour forger cet en-tête.
- **DDNS via DynHost OVH** : la box internet n'a pas d'IP publique fixe. Le
  registrar DNS étant OVH, on utilise DynHost (mécanisme natif OVH) plutôt
  qu'un service DDNS tiers, via le service `ddclient` (image
  `linuxserver/ddclient`) qui pousse périodiquement l'IP publique courante à
  OVH. **Protocole `ovh`, pas le générique `dyndns2`** : le protocole
  `dyndns2` de ddclient 4.x n'envoie pas le paramètre `system=dyndns` qu'exige
  l'API OVH pour DynHost (`HTTP 400 "Missing data for required field"` sans
  lui) ; le protocole `ovh` natif de ddclient l'ajoute automatiquement — voir
  `secrets/ddclient.conf.example`. Les identifiants DynHost
  (`secrets/ddclient.conf`, gitignoré) ne suivent pas la convention Django
  `_FILE` (qui attend une seule valeur) : c'est un fichier de configuration
  complet, géré comme les autres secrets du projet (gabarit `.example`
  versionné, fichier réel gitignoré). Le montage Docker de ce fichier n'est
  **pas** `:ro` (contrairement aux autres montages de config du projet) :
  l'image `linuxserver/ddclient` a besoin d'écrire (chown/chmod vers son UID
  interne 911) sur ce fichier au démarrage, ce qui échoue en lecture seule.
- **`SECURE_SSL_REDIRECT` volontairement désactivé côté Django** : Caddy fait
  déjà cette redirection en frontal ; l'activer aussi côté Django créerait deux
  endroits qui redirigent (risque de boucle si l'en-tête `X-Forwarded-Proto`
  n'est pas transmis correctement dans un scénario donné).

## API publique : pagination par curseur

Toute l'API pagine par curseur (`config/pagination.py`), plus par numéro de
page. La pagination par page payait un `COUNT(*)` sur toute la table à chaque
requête et un `OFFSET` qui fait lire puis jeter toutes les lignes précédentes :
mesuré le 2026-10-12 sur la base de production, la dernière page de
`/api/votes/` prenait 6,7 s et celle de `/api/elus-territoriaux/` 3,5 s. Avec
le curseur (`WHERE id > <dernier id vu> ORDER BY id LIMIT n`), une page de 50
se lit en quelques millisecondes à n'importe quelle profondeur, et une page
de 500 en quelques dizaines (mesure de la requête Django seule, sans le
trajet par Caddy).

- **Tri sur `id`** : le curseur exige une colonne unique (sinon des lignes
  sont sautées ou répétées entre deux pages), indexée et qui ne change jamais.
  La clé primaire est la seule à cocher les trois cases ; les imports en upsert
  gardent l'`id` des lignes existantes et ajoutent les nouvelles à la fin, donc
  un client qui parcourt l'API pendant un import ne perd rien. Le
  `Meta.ordering` des modèles ne s'applique donc pas à l'API.
- **Curseur partout**, y compris sur les petites listes (partis, lois...) qui
  n'en avaient pas besoin : une seule règle pour toute l'API plutôt que deux
  comportements à documenter.
- **`?page_size=`**, plafonné à 500 : moins de requêtes pour qui aspire une
  table entière, sans laisser une seule réponse grossir sans limite.
- **Ce qu'on perd** : le nombre total de résultats (`count`) et l'accès direct
  à la page N. Bascule franche, sans période de compatibilité `?page=N` :
  aucun consommateur de l'API n'était connu au moment du changement.
- **Filtres** (`config/api.py`, `FiltreParChamps`) : chaque vue déclare les
  siens (`filtres = {paramètre: (champ, type)}`), en égalité stricte ; une
  valeur mal formée renvoie 400 plutôt qu'une liste vide ou complète. Écrits
  à la main plutôt qu'avec django-filter (quelques égalités ne justifient pas
  une dépendance) ; drf-spectacular les documente via le filter backend.
  Avec le curseur, `?elu=` sur les votes reste à quelques millisecondes
  quelle que soit l'ancienneté de l'élu (mesuré sur la base de production).
- **Limitation de débit** (`LimitationParIP`) : par IP, `API_DEBIT_MAX`
  (120/min par défaut). Compteurs dans une base Redis dédiée (n° 2,
  `LIMITATION_URL`) : celle du cache est vidée après chaque tâche. Redis
  indisponible : la requête passe. `NUM_PROXIES = 1` : derrière Caddy, l'IP
  du client est la dernière de `X-Forwarded-For` ; sans ce réglage, tous les
  clients partageaient le compteur de l'IP de Caddy.

## Connecteurs d'import open data : Assemblée nationale et Sénat

`backend/integrations/assemblee_nationale.py` est un module partagé (pas une app
Django) qui sait parler au format de data.assemblee-nationale.fr : archives ZIP
de fichiers JSON issus d'une conversion XML, avec deux particularités récurrentes
de ce type de conversion, normalisées une fois pour toutes par ce module :

- une liste à un seul élément est réduite à un objet simple au lieu d'un tableau
  à un élément (`comme_liste()` normalise toujours en liste) ;
- un champ scalaire est parfois enveloppé dans `{"#text": "...", "@xsi:type":
  ...}` quand l'élément XML portait un attribut de typage, parfois une simple
  chaîne pour le même type de donnée sur un autre champ (`texte()` normalise).

Les 4 tâches Celery (`apps.elus.tasks.importer_elus_depuis_source`,
`apps.partis.tasks.importer_partis_depuis_source`,
`apps.scrutins.tasks.importer_scrutins_depuis_source`,
`apps.votes.tasks.importer_votes_depuis_source`) consomment ce module, chacune
responsable d'un seul modèle. Elles doivent tourner dans cet ordre (chacune
suppose que la précédente a déjà tourné — voir leur docstring) :

1. **elus** : télécharge l'archive "députés actifs" (AMO10, ~5 Mo), upsert sur
   `identifiant_source`. La circonscription et les dates de mandat viennent du
   mandat de type `"ASSEMBLEE"` de chaque acteur (les autres types de mandat —
   `GP`, `PARPOL`, commissions... — ne portent pas cette info).
2. **partis** : même archive (retéléchargée, voir le trade-off documenté dans le
   module), upsert des `Parti` à partir des organes de type `"GP"` (groupe
   parlementaire — la source distingue `GP` de `PARPOL`, le parti politique
   "réel" ; ce projet ne modélise que le groupe parlementaire, qui est aussi ce
   que référencent les scrutins) et des `AppartenancePartis` à partir des
   mandats de type `"GP"` de chaque acteur.
3. **scrutins (+ lois)** : télécharge l'archive "scrutins" (~25 Mo, un fichier
   JSON par scrutin). Pour chaque scrutin, upsert d'abord la `Loi` référencée
   par le champ source `objet.dossierLegislatif` (sur `dossierRef`, quand
   présent), puis upsert du `Scrutin` lui-même (sur `identifiant_source`) avec
   sa FK `loi` résolue. `url_source` (scrutin et loi) est reconstruite (pas
   fournie telle quelle par la source) sur le format observé du site public de
   l'AN : `/dyn/<legislature>/scrutins/<numero>` et
   `/dyn/<legislature>/dossiers/<dossierRef>`.

   Couverture du rattachement observée à l'import de la législature 17 :
   **31 % des scrutins** (2590 sur 8417) sont rattachés à l'une des 72 `Loi`
   identifiées — les 69 % restants (motions de censure, votes de procédure, et
   une partie des amendements) n'ont simplement pas ce champ renseigné côté
   source, il n'y a pas de rattrapage heuristique (ex: parsing du titre) : un
   rattachement absent reste absent plutôt que de risquer un mauvais
   regroupement basé sur une correspondance de texte approximative.
4. **votes** : même archive que scrutins (retéléchargée), résout les positions
   nominatives (`pours`/`contres`/`abstentions`/`nonVotants` dans chaque
   sous-groupe de `ventilationVotes`) vers des `Vote`. **Bulk upsert**
   (`bulk_create(update_conflicts=True, ...)` par lots de 5000), pas
   `update_or_create` ligne par ligne : une législature complète représente
   plusieurs milliers de scrutins et plus d'un million de votes nominatifs
   (1 192 945 lors du premier import complet, le 2026-07-14) — un upsert par
   ligne aurait été de l'ordre de l'heure, le bulk upsert prend ~2m30.

Chaque fonction de mapping (`elu_depuis_acteur`, `parti_depuis_organe`,
`appartenances_depuis_acteur`, `loi_depuis_scrutin`, `scrutin_depuis_source`,
`votes_depuis_scrutin`) est une fonction pure (aucun accès réseau/DB),
délibérément séparée de la tâche Celery qui l'orchestre : elle peut être testée
avec un simple dict Python (fixture), sans mock d'appel HTTP.

### Auteurs et rapporteurs de lois (`RoleLoi`)

`apps.scrutins.tasks.importer_roles_legislatifs_depuis_source` enrichit les
`Loi` déjà en base avec leurs auteurs et rapporteurs, depuis une 5e archive AN
jusque-là inutilisée : "dossiers législatifs"
(`integrations.assemblee_nationale.iter_dossiers_legislatifs()`, ~10 Mo,
toutes législatures confondues — l'appelant ne retient que les dossiers déjà
connus comme `Loi`, donc implicitement limités à la législature courante).

Pour chaque dossier, `roles_depuis_dossier()` (fonction pure) extrait :

- les **auteurs** (`initiateur.acteurs.acteur`) : présents uniquement pour
  une proposition de loi/résolution signée par un ou plusieurs députés,
  absents pour un projet de loi (initié par le Gouvernement via
  `initiateur.organes`, jamais par un acteur nommé) ;
- les **rapporteurs** (`rapporteurs.rapporteur`, avec `typeRapporteur` ∈
  rapporteur / pour avis / spécial / général), nommés à n'importe quelle
  étape de lecture d'un arbre `actesLegislatifs` imbriqué (parcouru
  récursivement).

Cette archive référence aussi des rapporteurs nommés côté Sénat, pour un
dossier examiné dans les deux chambres — mais avec un `acteurRef` qui ne
correspond à aucun `Elu(chambre="SENAT")` de ce projet (le Sénat est
identifié ici par matricule, un référentiel entièrement différent).
`roles_depuis_dossier()` ne filtre pas ces cas (elle reste pure, sans accès
DB) ; c'est la tâche qui ne retient que les `acteurRef` résolvant vers un
`Elu(chambre="AN")` existant — mesuré lors de la conception : 138 rôles
rattachés pour 231 ignorés (dont l'essentiel sont des rapporteurs Sénat) sur
l'ensemble de la 17e législature.

**Un seul rôle "Auteur"**, sans distinguer de "premier signataire" : l'ordre
de la liste source (`initiateur.acteurs.acteur`) n'est documenté nulle part
comme représentant un rang de signature — le distinguer aurait été une
supposition, pas un fait de la source.

Upsert en masse (`bulk_create(ignore_conflicts=True)`) sur la contrainte
d'unicité `(elu, loi, role)` : la source cite parfois un même rapporteur à
plusieurs étapes de lecture, les doublons qui en résulteraient sont
silencieusement ignorés plutôt que de faire échouer l'import.

### Auteurs et rapporteurs côté Sénat : rapprochement par nom, pas par identifiant

`apps.scrutins.tasks.importer_roles_legislatifs_depuis_senat` fait le même
travail que son pendant AN, mais sur une source bien moins structurée : la
page `senat.fr/dossier-legislatif/<slug>.html` n'a pas de champ dédié pour
ses auteurs/rapporteurs, seulement du texte libre. Deux motifs de texte
fixes (constatés empiriquement, pas un contrat de données officiel) se sont
révélés fiables :

- `Texte n° X (session) de <noms>, déposé au Sénat` pour les auteurs — le
  suffixe `(session)` et `au Sénat` (plutôt que `à l'Assemblée Nationale`)
  exclut les co-signataires AN d'un même dossier bicaméral ;
- `Rapport`/`Avis n° X (session) de <noms>, fait au nom/déposé/saisie` pour
  les rapporteurs (`Avis` = rapporteur pour avis), même suffixe de session
  pour exclure un rapport AN sans session sur le même dossier.

`integrations.senat.roles_depuis_texte()` (fonction pure, testée
indépendamment de la requête HTTP qui récupère la page — même séparation
que `_date_depuis_titre_seance()`) découpe ensuite la liste de noms qui
suit `de` : le nom de famille est en MAJUSCULES dans cette source
(`str.isupper()`, y compris accentué), le prénom en casse normale même
composé (`François-Noël`) — ça permet de les distinguer sans dictionnaire
de prénoms. Un marqueur de civilité (`M.`/`MM.`/`Mme`/`Mmes`) ne précède que
le premier nom d'un groupe qui le partage (`MM. X, Y, Z`), d'où un
découpage par virgule plutôt qu'un split sur ces marqueurs eux-mêmes.

**Rapprochement avec `Elu(chambre="SENAT")`, particule en moins** : le Sénat
affiche le nom sans particule de tête (`LA PROVÔTÉ`), alors que ce projet
stocke `de La Provôté` (`ODSEN_GENERAL.Nom_usuel`) — `_nom_elu_sans_particule()`
retire `de `/`d'` du nom stocké avant de comparer, constaté nécessaire en
testant contre des dossiers réels.

**Choix délibérément conservateur, différent du connecteur votes** : cette
tâche ne rattache un rôle qu'à un `Elu(chambre="SENAT")` déjà en base
(sénateur actif, ou "ancien" déjà importé à la volée par
`importer_votes_depuis_senat`) — elle ne crée **jamais** de nouveau sénateur
"ancien" par simple rapprochement de nom, contrairement au connecteur votes
qui le fait par matricule. Un nom seul (sans matricule) est jugé trop
fragile pour fonder la création d'une nouvelle personne en base : un
sénateur n'ayant jamais voté sur un scrutin importé ni siégeant aujourd'hui
reste donc invisible ici, gap documenté plutôt que comblé par une
supposition. Autre effet accepté : le même motif "Texte n° X (session) de
<noms>, déposé au Sénat" apparaît aussi pour un projet de loi, listant alors
les ministres l'ayant déposé (pas des sénateurs) — ils ne correspondent
simplement à aucun `Elu(chambre="SENAT")` et sont comptés comme ignorés,
sans conséquence.

**Un rapport de commission mixte paritaire (CMP) mélangeant rapporteurs AN
et Sénat sous un même numéro est ignoré en entier** : ce cas qualifie
explicitement chaque nom (`sénateur`/`député(e)`) dans le texte, repéré par
la simple présence du mot "député" dans le passage capturé — distinguer
fiablement qui est sénateur de qui est député dans ce cas précis
demanderait un analyseur dédié pour un cas relativement rare, jugé
disproportionné face au risque d'attribuer un rôle à la mauvaise chambre.

### Connecteur Sénat : exports JSON + scraping HTML, pas d'archive bulk

`backend/integrations/senat.py` parle au Sénat, dont le format diffère assez
de l'AN pour justifier un module séparé plutôt qu'une extension du module AN
(CLAUDE.md l'anticipait déjà) :

- **Sénateurs** : exports JSON structurés sur data.senat.fr
  (`ODSEN_GENERAL.json` pour l'identité, `ODSEN_HISTOGROUPES.json` pour
  l'historique de groupe), joignables par `Matricule` — même niveau de
  qualité que l'AN. Les **mandats** viennent en revanche de la table
  `elusen` du dump PostgreSQL complet `export_sens.zip` (même site, même
  matricule), pas de `ODSEN_ELUSEN.json` : voir "Mandats sénatoriaux" plus
  bas. Le dump sert aussi de **repli** aux deux exports JSON (voir
  "Exports JSON indisponibles" plus bas). L'historique de groupe est
  **réécrit** par la source, pas seulement complété : après un
  renouvellement, l'appartenance provisoire « aucun groupe » disparaît une
  fois les groupes constitués, et une appartenance en cours peut porter une
  date de fin future. L'import supprime donc les appartenances d'un
  sénateur que la source ne contient plus, et traite une date de fin future
  comme une appartenance en cours.
- **Scrutins** : aucune archive équivalente. Seul le détail des votes
  nominatifs par scrutin est un export JSON propre
  (`senat.fr/scrutin-public/<session>/scr<session>-<numero>.json`,
  `vote` ∈ `p`/`c`/`a`/`n` — pour/contre/abstention/n'a pas pris part). Le
  titre, la date, le résultat et le dossier législatif ne sont disponibles
  qu'en scrapant les pages HTML publiques (`senat.fr/scrutin-public/`,
  `senat.fr/dossier-legislatif/`, via `beautifulsoup4`) — pas de contrat de
  données officiel sur ces pages, contrairement aux exports JSON ci-dessus.

Les 4 tâches Celery (`apps.elus.tasks.importer_elus_depuis_senat`,
`apps.partis.tasks.importer_partis_depuis_senat`,
`apps.scrutins.tasks.importer_scrutins_depuis_senat`,
`apps.votes.tasks.importer_votes_depuis_senat`) sont **distinctes** des 4
tâches AN (pas un paramètre `source=` sur les tâches existantes), cohérent
avec le nommage déjà en place et avec le fait que les fonctions de mapping
pures des deux sources n'ont de toute façon rien en commun à mutualiser.
Même ordre de dépendance que l'AN (elus → partis → scrutins → votes).

**Portée élus : "actif aujourd'hui", pas "élu depuis le dernier
renouvellement"** — le Sénat n'a pas d'équivalent "législature" (renouvelé
par moitié tous les 3 ans, dernier renouvellement partiel le 24 septembre
2023). Filtrer par date de mandat s'est avéré à la fois **inapplicable**
(à la conception, `ODSEN_ELUSEN.json` n'avait aucun mandat 2023 — voir
"Mandats sénatoriaux" ci-dessous ; `ODSEN_GENERAL.json`, lui, a 348 lignes
`Etat="ACTIF"`, exactement l'effectif réel) et **structurellement faux** : se limiter aux
sénateurs élus en 2023 aurait exclu l'autre moitié de l'hémicycle (élue en
2020, mandat en cours jusqu'en 2026) qui vote sur exactement les mêmes
scrutins. `importer_elus_depuis_senat` filtre donc sur `Etat == "ACTIF"`
côté `ODSEN_GENERAL.json`. `Elu.date_debut_mandat`/`date_fin_mandat`
restent vides si la source n'a aucun mandat daté pour ce sénateur — un
sénateur actif n'est jamais ignoré pour cette seule raison. C'est
précisément pour cette raison que
`Elu.mandat_en_cours` (affichage front : distinction élus actuels/anciens,
voir plus bas) est un champ à part, positionné explicitement par chaque
tâche d'import plutôt que déduit de `date_fin_mandat` vide — qui l'est aussi
bien pour un mandat réellement en cours que pour un ancien sénateur importé
à la volée sans mandat daté dans la source.

**Mandats sénatoriaux : dump `export_sens.zip` plutôt que
`ODSEN_ELUSEN.json`** (changé le 2026-09-30). Comparaison ligne à ligne avec
la table `elusen` du dump complet de la même base : l'export JSON omet
**tous** les mandats dont la date de fin est vide (les 169 mandats en cours,
dont ceux issus du renouvellement 2023) ainsi que des mandats clos au type
de mandat vide (207 lignes manquantes au total). Ce n'est pas un retard
ponctuel lié à un renouvellement : constaté dès juillet 2026 et toujours
présent dans l'export régénéré le 2026-09-30. Conséquence : 185 des 348
sénateurs actifs avaient une date de début fausse (mandat 2017 d'un·e
réélu·e de 2023) ou vide. Le dump couvre les 348. `integrations.senat.
iter_mandats_senatoriaux()` télécharge le ZIP (~8 Mo, ~60 Mo de SQL
décompressé), lit le fichier en flux jusqu'à la fin du seul bloc `COPY
elusen` (colonnes repérées par nom dans l'en-tête, `\N` → None) et
normalise chaque ligne en `{matricule, date_debut, date_fin}`. Un dump brut
n'est pas un format publié avec un contrat : si la table ou une colonne
attendue disparaît, l'import échoue (ValueError/KeyError) plutôt que de
produire des dates vides en silence.

**Dump vide : mise à jour dégradée, mais tâche en échec** (2026-10-02).
Les 1er et 2 octobre 2026, au lendemain du renouvellement sénatorial, le
Sénat a publié un dump sans aucune table (SQL de 505 octets), republié
complet le 2 à 12h05 ; les exports ODSEN_* étaient, eux, déjà à jour. Sans
dump, `importer_elus_depuis_senat` échouait d'emblée : le site affichait les
68 sortant·es comme en fonction et ignorait les 68 nouveaux élus.
`integrations.senat.DumpSenatVide` distingue désormais ce cas (aucun bloc
`COPY`) d'une table manquante dans un dump qui en contient d'autres
(changement de schéma, toujours une ValueError). Sur dump vide, la tâche met
à jour la liste des actifs depuis ODSEN_GENERAL, clôt les sortants, garde
les dates des mandats déjà en cours et date les nouveaux du début des
mandats du renouvellement (`DEBUT_MANDATS_TRIENNAT_COURANT`, premier jour
ouvrable d'octobre) — **puis échoue quand même** avec `DumpSenatVide`, pour
que la source dégradée reste visible dans les résultats de tâches (choix de
l'utilisateur). `importer_votes_depuis_senat` fait de même : les votes sont
importés, seul·es les ancien·nes importé·es à la volée restent sans dates de
mandat. Aucune relance automatique : le dump se republie au mieux la nuit
suivante, l'exécution quotidienne suffit et corrige les dates approchées.
Testé sur une copie de la base : résultat identique au vrai dump (348 en
mandat, 68 clos, 68 entrants au 1er octobre 2026).

**Exports JSON indisponibles : repli sur le dump** (2026-10-06). Situation
inverse : le 6 octobre 2026, `ODSEN_GENERAL.json` et
`ODSEN_HISTOGROUPES.json` renvoyaient une page HTML de connexion
(« Data exporter – Connexion », statut 200) au lieu du JSON, alors que le
dump, revenu complet, contenait déjà les groupes formés après le
renouvellement. Les imports élus, partis et votes Sénat échouaient tous, et
plus de la moitié du Sénat restait « sans groupe » sur le site.
`integrations.senat._json_ou_dump` relit alors les mêmes lignes dans le
dump, au format des exports : table `sen` pour l'identité, `memgrppol`
(appartenances) et `grppol` (nom du groupe, `grppollibcou`) pour les
groupes. Comparé aux données importées depuis le JSON : identités et
appartenances identiques. Seul un corps qui n'est pas du JSON déclenche le
repli ; une erreur HTTP ou réseau reste retentée, et si le dump est vide lui
aussi, c'est l'erreur du JSON qui remonte. Le JSON reste la source
principale, le dump ayant été vide plusieurs jours (voir ci-dessus).
Contrairement au dump vide, la tâche réussit : les données sont complètes,
seul un avertissement est journalisé.

**Portée élue élargie côté votes, pour des décomptes complets** : se limiter
aux seuls sénateurs actifs aurait sous-compté les votes des scrutins
importés — un sénateur ayant depuis quitté ses fonctions (décès, démission
pour devenir ministre...) mais ayant voté à l'époque disparaîtrait des
décomptes juste parce qu'il n'est plus en fonction aujourd'hui (écart mesuré
avant correctif : 15 votants sur 347, soit 4,3 %, sur un scrutin de novembre
2024). `apps.votes.tasks.importer_votes_depuis_senat` importe donc à la
volée (`_importer_senateur_ancien_a_la_volee`) tout sénateur "ANCIEN"
rencontré dans l'export de votes d'un scrutin importé mais absent de la
table `Elu` — Elu **et** ses appartenances de partis (réutilise les
fonctions pures de `apps.partis.tasks`, pas dupliquées), pour que son parti
au moment du scrutin (`Elu.parti_a_la_date`) reste résoluble comme pour
n'importe quel autre élu. Ce périmètre élargi ne couvre que les sénateurs
ayant effectivement voté sur un scrutin importé, pas tout l'historique du
Sénat.

**Scrutins et dossiers législatifs (Loi)** : sessions couvertes
(`integrations.senat.SESSIONS`, une entrée par session parlementaire
oct.→sept.) depuis la session qui suit le renouvellement de 2023. Le lien
vers le dossier législatif (`/dossier-legislatif/<slug>.html`) est présent
sur la page liste d'une session pour ~98 % des scrutins (359/367 constaté
sur la session 2024-2025) — bien plus fiable que l'AN (31 %) — donc inclus
dès la première livraison de ce connecteur, contrairement à l'AN où ce
rattachement avait été un chantier séparé.

**Session qui vient de s'ouvrir** : la page liste
`senat.fr/scrutin-public/scr<session>.html` n'existe pas (404) tant que la
session n'a eu aucun scrutin public — constaté le 2026-09-30 pour la session
2026-2027. Pour pouvoir ajouter une session à `SESSIONS` dès son ouverture
(sans attendre son premier scrutin ni faire échouer les tâches Beat
quotidiennes en attendant), `iter_scrutins_session` traite ce 404 comme une
session vide, **pour la dernière entrée de `SESSIONS` uniquement** : un 404
sur une session plus ancienne signale un vrai problème (URL changée côté
Sénat) et doit remonter.

**`Scrutin.titre` tronqué à 500 caractères, `description` non tronquée** :
l'"objet" d'un amendement cosigné par plusieurs groupes peut largement
dépasser les 500 caractères du champ `titre` (jamais le cas côté AN) —
`scrutin_depuis_source_senat` tronque `titre` (avec "…") et conserve le
texte intégral dans `description` (`TextField`, jusque-là inutilisé côté
Sénat).

**Un scrutin sur ~460 n'a pas d'export de votes (404)** : constaté
empiriquement (ex: `scr2023-101`) qu'un scrutin dont la page détail existe
peut n'avoir aucun export JSON de votes nominatifs — vraisemblablement un
mode de vote (à main levée...) sans décompte individuel.
`integrations.senat.scrutin_votes()` renvoie `None` dans ce cas plutôt que
de lever une exception : ce n'est jamais une erreur réseau transitoire, la
tâche l'ignore sans déclencher de retry Celery.

**`Code_du_groupe_politique` est un code interne historique, pas le sigle
affiché** : le groupe "Les Républicains" du Sénat y porte le code `"UMP"`
(jamais renommé depuis 2015), "RDPI" porte `"LREM"`, "CRCE-Kanaky" porte
`"CRC"`, etc. — aucun des 5 groupes concernés ne correspondait aux entrées
de la migration de seed AN existante (voir "Répartition des votes par
parti" ci-dessous) : migration dédiée
`apps/partis/migrations/0007_seed_position_politique_senat.py`.

Import réel vérifié sur une pile Docker isolée avant mise en production :
372 élus, 27 partis, 922 scrutins (sessions 2023 à 2025), 241 lois, 319 955
votes — un scrutin de test recoupé exactement avec les totaux officiels du
Sénat après le correctif de portée élargie ci-dessus.

### Sessions Sénat antérieures à 2020 : tâches manuelles séparées, pas une extension de `SESSIONS`

`integrations.senat.SESSIONS` est parcourue **intégralement à chaque
exécution planifiée** (Beat) par `importer_scrutins_depuis_senat`/
`importer_votes_depuis_senat` : une requête HTTP par scrutin de chaque
session de la liste, y compris les sessions déjà closes, sans vérifier au
préalable si le scrutin est déjà en base (le upsert encaisse la redondance,
mais le réseau est sollicité à chaque fois) — contrairement à l'AN, dont les
législatures terminées ont eu dès le départ leur propre tâche manuelle
(`*_legislatures_anterieures`), jamais rejouée par Beat.

En étendant la couverture aux sessions 2006-2019 (borne basse constatée
empiriquement le 2026-09-14 : `senat.fr/scrutin-public/scr<session>.html`
répond 200 avec un contenu exploitable jusqu'à 2006, 404 dès 2005 et pour
toute année antérieure testée — limite réelle du site, pas de notre code),
les ajouter simplement à `SESSIONS` aurait fait porter ce même coût,
indéfiniment tous les jours, à ~14 sessions supplémentaires qui ne
changeront plus jamais. Choix retenu à la place : `integrations.senat.
SESSIONS_ANTERIEURES` (liste séparée) + deux tâches manuelles UNIQUEMENT
(`apps.scrutins.tasks.importer_scrutins_sessions_anterieures_senat`, `apps.
votes.tasks.importer_votes_sessions_anterieures_senat`), jamais planifiées
via Beat — même principe que `LEGISLATURES_ANTERIEURES` côté AN. La logique
commune a été factorisée (`_importer_scrutins_senat(sessions)`/
`_importer_votes_senat(sessions)`, appelées avec `SESSIONS` ou
`SESSIONS_ANTERIEURES` selon la tâche) plutôt que dupliquée.

Format vérifié identique à `SESSIONS` sur un échantillon (session 2006) avant
d'écrire le code : page liste, export JSON des votes (mêmes codes
`p`/`c`/`a`/`n`), page détail (motif "séance du ..." pour l'extraction de
date), lien `dossier-legislatif/` — aucun quirk de format détecté, à la
différence des législatures AN antérieures. Les exports d'identité
(`ODSEN_*`) étant déjà des exports historiques complets ("actuel ou ancien",
voir plus haut) et le mécanisme `_importer_senateur_ancien_a_la_volee` déjà
générique par rapport à la session, aucun changement n'a été nécessaire côté
`apps.elus.tasks`/`apps.partis.tasks` pour cette extension.

### `Scrutin.resultat` (adopté/rejeté)

Champ mappé depuis `scrutin.sort.code` de la source (deux valeurs observées sur
l'ensemble de l'archive scrutins de la législature 17 : `"adopté"`/`"rejeté"`,
voir `RESULTAT_PAR_CODE_SORT` dans `apps/scrutins/tasks/an.py`). Ajouté après coup
en constatant que la fiche scrutin affichait qui avait voté quoi sans jamais
dire si le texte était passé — information aussi essentielle que le détail des
votes pour un site de transparence.

### Résumé et "mesures phares" d'une loi : dérivés des votes, jamais générés

La fiche `/lois/<slug>/` affiche un résumé et des "mesures phares", **sans
génération de texte par IA ni curation manuelle** (délibérément, discuté avec
l'utilisateur — les deux autres options envisagées : résumé généré par LLM à
l'import, ou rédaction humaine au cas par cas) :

- **Vote(s) sur l'ensemble** : les scrutins dont le titre commence par
  "l'ensemble" — formulation fixe et systématique utilisée par l'AN pour le
  vote d'adoption finale d'un texte, par opposition à un article ou un
  amendement précis. Ce n'est pas une correspondance de texte approximative
  (contrairement à un rapprochement scrutin ↔ loi par titre, rejeté plus haut) :
  c'est un préfixe fixe généré programmatiquement par la source elle-même.
- **Mesures phares** : parmi les autres scrutins du dossier, ceux dont l'écart
  de voix (pour vs contre) est le plus faible — donc les plus disputés,
  calculé par simple agrégation SQL (`annotate(Count(...))`) sur les `Vote`
  réels, sans aucune interprétation de contenu.

Garantit que tout ce qui est affiché est 100 % traçable à un vote réellement
enregistré, au prix d'un résumé moins narratif qu'un texte rédigé.

### Date et statut affichés dans la liste des lois : sous-requêtes, pas de prefetch

La liste `/lois/` affiche, avant le titre de chaque loi, sa date et son statut
(Adopté / Rejeté / En cours d'examen) — même notion de "vote sur l'ensemble" que
ci-dessus, mais calculée pour jusqu'à 50 lois par page plutôt que pour une seule
(fiche détail). Précharger tous les scrutins de chaque loi (`prefetch_related`,
l'approche de `LoiDetailView`) aurait chargé plusieurs centaines de lignes par
loi rien que pour n'en garder qu'une (certaines lois dépassent 400 scrutins) :
`LoiListView.get_queryset` annote plutôt directement le queryset avec des
sous-requêtes corrélées (`OuterRef`/`Subquery`) qui ne renvoient que la date et
le résultat du dernier "vote sur l'ensemble" (ou, à défaut, la date du dernier
scrutin connu, pour une loi encore en cours d'examen). Le tout tient en 2
requêtes SQL pour toute la page, quel que soit le nombre de scrutins des lois
affichées.

Depuis l'import des étapes (section suivante), ce calcul n'est plus qu'un
**repli** pour les lois sans étapes (Sénat) : le statut d'une loi AN vient de
`Loi.statut`, et la liste est triée par **dernière activité** (étape ou
scrutin, `annoter_activite_lois` dans `apps/site/views/lois.py`, mêmes
sous-requêtes corrélées) plutôt que par nombre de scrutins.

**Index composites (2026-10-11)** : ces sous-requêtes ("le dernier scrutin /
la dernière étape de cette loi", `ORDER BY date DESC LIMIT 1`) s'appuyaient
sur les seuls index simples des clés étrangères `loi_id` : PostgreSQL relisait
et triait tous les scrutins et toutes les étapes de chaque loi, et le
`GROUP BY` du comptage des scrutins les lui faisait évaluer une fois par ligne
jointe plutôt qu'une fois par loi. Tant que la plupart des lois avaient peu de
scrutins, ça passait ; une fois les scrutins-amendements rattachés à leur loi
(voir "`Scrutin.expose_sommaire`"), `/lois/` montait à ~3 s et l'accueil à
~2,5 s. Deux index composites, `Scrutin (loi, -date_scrutin)` et
`EtapeLoi (loi, -date, -ordre)`, transforment chaque sous-requête en lecture
de la première entrée d'index : ~0,3 s pour les deux pages (mesuré sur une
copie de la base de production ; les deux sont nécessaires, le premier seul
laissait `/lois/` à ~1,7 s). Ils remplacent les index simples sur `loi_id`
(`db_index=False` sur les deux clés étrangères), qu'ils couvrent. Désactiver
le JIT de PostgreSQL, qui coûtait ~0,9 s sur cette requête, n'apporte plus
rien une fois ces index en place (coût estimé sous son seuil de déclenchement).

Même passe, index supprimés car inutiles : `Vote.elu` (doublon de l'index
de la contrainte unique `(elu, scrutin)`, qui commence par `elu` — ~100 Mo
et autant d'écritures à chaque import de votes), et les deux index
`..._like` que Django crée d'office pour les `CharField` uniques
`EluTerritorial.slug`/`identifiant_source` (ils ne servent qu'aux recherches
`LIKE 'préfixe%'`, qu'aucune requête du projet ne fait sur ces champs ;
~117 Mo). Ceux de `Scrutin.identifiant_source`, eux, servent
(`startswith="senat-…"`) et restent.

### Étapes des dossiers législatifs et statut des lois (`EtapeLoi`)

**Constat de départ (2026-09-22)** : le site semblait figé en septembre alors
que le Parlement travaillait. Les derniers scrutins dataient du 21 juillet (pas
de séance publique avant l'ouverture de la session ordinaire, 1er jour ouvrable
d'octobre, sauf session extraordinaire), mais les commissions siégeaient
(37 réunions, 63 dépôts et 8 promulgations entre le 1er août et le 22
septembre). Or seuls 195 des 3 138 dossiers de la 17e législature existaient en
base : ceux qui avaient au moins un scrutin public. Les votes en commission,
eux, ne sont pas nominatifs (à main levée) : ils ne peuvent pas alimenter
`Vote`, il n'y a pas de "qui vote quoi" en commission à afficher.

**Choix** : importer le **parcours** des textes plutôt que des votes, depuis
l'arbre `actesLegislatifs` de l'archive "dossiers législatifs" de l'AN (déjà
téléchargée pour les rôles et le rattachement `voteRef`) :

- une `EtapeLoi` par acte daté (les nœuds intermédiaires de l'arbre n'ont
  jamais de date : ce sont des regroupements). Le dossier AN contient aussi
  les étapes au Sénat d'un texte examiné par les deux chambres, la CMP, le
  Conseil constitutionnel et la promulgation. Les réunions de commission
  déjà inscrites à l'agenda (date future) sont importées et affichées comme
  "prévues" ;
- **périmètre de création de `Loi` (choix du 2026-09-22)** : tout texte de
  loi (projet/proposition de loi ordinaire, organique, constitutionnelle, de
  finances, de financement de la sécurité sociale, de ratification...) ayant
  **dépassé le simple dépôt** (rapporteur nommé, réunion de commission,
  séance...), même sans aucun scrutin public : ~430 textes de plus pour la
  17e législature. Exclus : les ~1 700 propositions de loi jamais examinées
  (dépôt et renvoi en commission sont automatiques), les résolutions,
  rapports, missions d'information et commissions d'enquête, les dossiers
  fusionnés dans un autre ;
- **`Loi.statut`** (choix du 2026-09-22, tranche la question ouverte du
  libellé "En cours d'examen", trompeur pour ~1 loi sur 4) : calculé par
  `statut_depuis_etapes` depuis le code de la dernière étape passée
  (promulgation, décision en séance, CMP, commission...), plus la chambre où
  se trouve le texte ("Transmise au Sénat", "En commission à l'Assemblée").
  Dénormalisé pour trier/filtrer la liste. Réservé aux textes de loi : une
  motion de censure garde l'affichage par vote sur l'ensemble ;
- **"Non abouti (législature terminée)"** : un texte encore "en cours" dont la
  dernière étape précède le début de la législature courante
  (`integrations.assemblee_nationale.DEBUT_LEGISLATURE`, lu dans la source)
  — ~720 textes des 14e-16e législatures, qui s'afficheraient sinon "En
  commission" depuis 2016. Pas "caduc" : juridiquement, un texte transmis au
  Sénat ne devient pas caduc en fin de législature AN ;
- noms de commission résolus via le référentiel des organes de l'AN (AMO10),
  ~99 % de résolution ; les autres (commissions spéciales dissoutes)
  restent sans nom plutôt que d'être devinés ;
- **texte de chaque étape (`EtapeLoi.texte`, choix du 2026-12-04)** : la
  référence du document que porte l'acte (texte adopté d'une décision, texte
  de la commission d'un rapport, texte déposé), stockée telle quelle ; le lien
  s'en déduit (`integrations.assemblee_nationale.url_document`). L'AN sert
  ses textes à `/dyn/opendata/<référence>.html`, pas ceux du Sénat (404) :
  un texte du Sénat se trouve par session et numéro
  (`senat.fr/leg/tas26-010.html`), la session courant d'octobre à
  septembre. Rapports et avis ne sont pas liés : un rapport budgétaire en
  tomes n'a pas de page à sa référence ;
- **`Loi.nature`** : libellé de la procédure du dossier AN (« Proposition de
  loi ordinaire », « Projet de loi de finances de l'année »), pour la carte
  d'identité de la fiche ; vide pour une loi sans dossier AN.

**Affichage (fiche loi, 2026-12-04)** : une frise des grandes étapes (dépôt,
une lecture par chambre, CMP, Conseil constitutionnel, promulgation), chacune
dépliable en sous-étapes regroupées par moment (commission au fond,
commissions pour avis, séance, décision), le détail brut restant accessible
(`apps/site/frise_loi.py`). Sans ce regroupement, les dizaines de réunions de
commission d'un budget noyaient la décision. Les étapes encore à franchir
d'un texte en cours sont des étapes types expliquées en une phrase, pas des
données.

**Limites connues** : les lois du Sénat sans dossier AN tirent leur parcours
d'une autre source, voir "Parcours des lois du Sénat sans dossier AN"
ci-dessous ; celles qui ont un dossier AN sont fusionnées dans la loi AN.
Une proposition de loi dont la discussion en séance n'a pas abouti
faute de temps (niche) reste "Discussion entamée en séance" : c'est exact, la
date de dernière activité affichée à côté permet de le relativiser.

### Fusion des lois Sénat dans la loi AN du même texte

**Constat (2026-09-23)** : un texte examiné par les deux chambres existait en
deux `Loi` — une créée depuis les scrutins AN, une depuis senat.fr — donc deux
fiches, chacune avec la moitié des votes, et seule la fiche AN avait le
parcours et le statut (le dossier AN contient aussi les étapes au Sénat). Les
1 035 lois Sénat n'avaient ni frise ni statut.

**Rapprochement** : le dossier AN donne le lien vers le dossier du Sénat
(`titreDossier.senatChemin`, formats `/dossier-legislatif/<slug>.html` et
`/dossierleg/<slug>.html`), dont le `<slug>` est exactement
l'`identifiant_source` d'une `Loi` du Sénat. Mesuré sur la base réelle :
**712 lois Sénat sur 1 035** ont une loi AN jumelle (14e-17e législatures).
Stocké dans `Loi.identifiant_senat` par l'import des étapes (1 596 lois AN ont
un dossier au Sénat).

**Choix (décision utilisateur du 2026-09-23) : fusion plutôt qu'un simple
lien entre deux fiches** — une loi = une page, avec les votes des deux
chambres, sans doublon dans la liste. Contrepartie acceptée : une opération
destructive (la `Loi` Sénat est supprimée) et des imports qui doivent
retrouver la bonne fiche chaque nuit :

- `fusionner_lois_senat` (appelée à la fin de chaque import des étapes)
  déplace `Scrutin.loi` et les `RoleLoi` de la loi Sénat vers la loi AN,
  puis la supprime (une transaction par loi). Idempotente : ne trouve plus rien au passage suivant ;
- `importer_scrutins_depuis_senat` rattache directement à la loi AN les
  scrutins d'un dossier déjà relié, sans recréer de loi Sénat. Un dossier
  pas encore relié (texte tout juste transmis) crée une loi Sénat, fusionnée
  à l'import des étapes suivant ;
- `importer_roles_legislatifs_depuis_senat` parcourt aussi les dossiers
  Sénat des lois AN reliées : ~1 900 pages senat.fr par jour au lieu de
  ~1 035, en échange des rapporteurs sénateurs des textes d'origine AN ;
- **pas de redirection** de l'ancienne adresse de la fiche Sénat (404) :
  le site n'était pas encore partagé ni référencé (choix du 2026-09-23). À
  revoir si une fusion de ce type devait avoir lieu après sa mise en avant ;
- côté site : pastilles AN + Sénat, liens vers les deux dossiers officiels,
  chambre indiquée sur chaque vote, et le filtre "Sénat" de la liste inclut
  les lois AN qui ont un dossier au Sénat.

**Reste hors périmètre de la fusion** : les lois du Sénat sans dossier AN
(sessions 2006-2012 surtout, correspondant à la 13e législature AN absente
de l'open data, et des propositions de résolution propres au Sénat). Elles
gardent leur propre fiche, avec un parcours tiré de dosleg (section
suivante).

### Parcours des lois du Sénat sans dossier AN (base « dosleg »)

**Source** : le dump PostgreSQL de la base des dossiers législatifs du Sénat
(`data.senat.fr/data/dosleg/dosleg.zip`, régénéré chaque nuit), lu par
`integrations.senat.iter_dossiers_dosleg` en **une seule passe** sur le
fichier (`tables_dump`), en ne gardant que les colonnes utiles. Une `Loi`
du Sénat s'y retrouve par `trim(loi.signet)`, son `identifiant_source`.

**Ce que la base donne** : les versions datées du texte (`texte`, chaînée
par `loi` → `lecture` → `lecass` → `texte`), dont l'origine (`oritxt`) dit
l'événement : « déposé au Sénat », « adopté par le Sénat », « transmis à
l'Assemblée nationale », « adopté définitivement »… S'y ajoutent la
promulgation (`loi.loidatjo`, date du Journal officiel) et la décision du
Conseil constitutionnel (`deccoc`).

**Choix : traduire dans les codes d'acte de l'AN** plutôt que d'introduire
un second format : `SN1-DEPOT`, `SN1-DEBATS-DEC`, `AN1-DEPOT`, `CMP-DEC`,
`CMP-DEBATS-SN-DEC`, `CC-CONCLUSION`, `PROM-PUB`… (table
`SUFFIXE_PAR_ORIGINE_DOSLEG` dans `apps/scrutins/tasks/senat.py`). La frise
de la fiche (regroupement par préfixe du code) et `statut_depuis_etapes`
fonctionnent ainsi sans changement. La conclusion d'une décision est le
libellé de l'origine (« adopté définitivement par l'Assemblée nationale ») :
« définitivement », « par le Congrès » et « devenu résolution » comptent
désormais comme une adoption définitive, et « considéré comme rejeté »
comme un rejet ; aucun statut AN n'en a changé à la mise en place. Une
origine non prévue par la table est ignorée et comptée dans le résultat de
la tâche, pas devinée. Comme à l'AN, seuls les textes de loi (groupes
`pjl`, `ppl`, `cvn` de `typloi`) reçoivent un statut ; une résolution a sa
frise mais garde l'affichage par vote.

**Contrôle à la mise en place** : comparé à l'état officiel de chaque loi
dans dosleg (`etaloi`), les textes promulgués et rejetés y sont tous
reconnus comme tels.

**Import** : `importer_etapes_lois_depuis_senat`, chaque nuit après
l'import des scrutins du Sénat (qui crée les lois du Sénat nouvellement
votées). Les étapes dosleg ont un `identifiant_source` préfixé `SNDL-` :
l'import ne supprime que celles-là, disparues de la source. Une loi du
Sénat fusionnée ensuite dans une loi AN perd ces étapes avec elle
(`CASCADE`), le dossier AN les couvrant.

**Compléments des lois AN reliées** : le dossier AN d'un texte examiné par
les deux chambres s'arrête parfois avant la fin de son parcours. Une
convention retirée au changement de législature puis redéposée s'affichait
« Retirée » alors qu'elle a été promulguée ; une décision du Sénat non
reportée laissait un texte rejeté « En commission » ou « Non abouti ».
La même tâche ajoute donc aux lois AN reliées (`Loi.identifiant_senat`)
les seules étapes **décisives** de dosleg absentes de leur frise :
décisions en séance, Conseil constitutionnel, promulgation
(`complements_dosleg`). Une étape est absente s'il n'y a pas d'étape AN de
même catégorie et de même chambre à trois jours près ; une promulgation
n'est jamais doublée, l'AN datant la loi et dosleg le Journal officiel.
Les étapes de commission ne sont pas reprises : l'AN les détaille
davantage. Le statut est recalculé sur l'ensemble, et l'import AN de la
nuit suivante en fait autant (`etapes_completees`) en épargnant les étapes
`SNDL-` : sans cela, le statut basculerait chaque nuit d'un import à
l'autre. Quand l'AN rattrape une décision, le complément devient inutile
et disparaît au passage suivant. Pour qu'un complément prenne sa place
dans la frise, les étapes sont triées par date, puis par `ordre`, qui ne
départage plus que les étapes d'un même jour (un complément venant après
celles de l'AN). Les écarts restants avec l'état officiel du Sénat
viennent du dossier AN lui-même (étape datée après la promulgation, date
aberrante).

**dosleg ne remplace pas l'archive AN** : les textes jamais transmis au
Sénat n'y figurent pas, et le travail à l'AN s'y réduit aux versions du
texte (pas de réunions de commission, de nominations, d'agenda, ni de lien
vers les scrutins).

### `Scrutin.expose_sommaire` : la justification de l'auteur d'un amendement

Sur demande explicite, la fiche scrutin d'un amendement affiche son "exposé
sommaire" — le texte rédigé par l'auteur pour justifier son amendement,
disponible dans l'archive "amendements" de l'AN
(`amendement.corps.contenuAuteur.exposeSommaire`), tel quel (texte officiel,
jamais reformulé ni résumé par une IA — même principe que le reste du site).

**Rapprochement scrutin → amendement par séance et numéro (depuis le
2026-10-11)** : un numéro d'amendement (ex: "1217") n'est unique qu'au sein
d'un texte. Mais l'archive scrutins donne la séance de chaque scrutin
(`seanceRef`) et l'archive amendements la séance où chaque amendement a été
discuté (`seanceDiscussionRef`), avec le même identifiant ; une séance
n'examinant le plus souvent qu'un texte, le couple (séance, numéro) désigne
l'amendement sans avoir besoin de connaître la `Loi` du scrutin. Les numéros
de la source sont ramenés à la forme du titre ("I-921 (Rect)" → "921", lois
de finances et amendements rectifiés). Quand deux amendements de même numéro
ont été discutés dans la même séance (deux textes, ou première et seconde
partie d'une loi de finances), seul celui dont l'auteur est cité dans le
titre du scrutin est retenu ; sans départage, le scrutin reste sans exposé
plutôt que d'en afficher un faux. Voir `fiche_amendement`/`choisir_expose`
dans `apps/scrutins/tasks/exposes.py`.

Avant cette date, le rapprochement se faisait par (dossier, numéro), donc
seulement pour les scrutins dont la `Loi` était connue — une minorité des
scrutins-amendements. Il est conservé en repli, mais il se trompait plus
d'une fois sur dix là où on peut le vérifier (article cité dans le titre du
scrutin comparé à l'article visé par l'amendement retenu, mesuré sur la
17e) : un dossier regroupe plusieurs lectures, chacune avec ses propres
amendements n° 1, n° 2... La méthode par séance ne présente, au même
contrôle, que des écarts dus à la renumérotation des articles entre deux
versions d'un texte. D'où l'option `retraiter=True` des tâches, pour
recalculer les exposés existants.

**Rattachement à la `Loi` par le même biais (depuis le 2026-10-11)** :
l'amendement retrouvé par sa séance donne aussi son dossier législatif
(chemin du fichier dans l'archive). Les scrutins-amendements encore sans
`Loi` y sont rattachés dans le même passage (`_rattacher_scrutins_a_dossiers`,
même règle de départage, `choisir_dossier`), la `Loi` étant créée depuis
l'archive "dossiers législatifs" si elle manque ; une `Loi` déjà posée n'est
jamais remplacée. Sur la 17e, c'est l'essentiel des scrutins d'amendement
qui rejoint ainsi sa loi, au lieu d'une minorité. Conséquence côté
affichage : un texte budgétaire ou très amendé compte plusieurs centaines de
scrutins, d'où la pagination htmx de "Tous les scrutins" sur la fiche loi
(`LoiDetailView.SCRUTINS_PAR_PAGE`, fragment `_loi_scrutins_fragment.html`)
; les "mesures phares" (votes les plus serrés) portent désormais surtout sur
des amendements.

**Archive téléchargée en entier, plus de requêtes Range** : l'archive
"amendements" fait ~300 Mo pour la législature. Elle a d'abord été lue par
requêtes HTTP Range ciblées (`remotezip`, quelques dossiers seulement) ;
abandonné parce que le rapprochement par séance a besoin de tous les
amendements, et parce que ces requêtes coupaient très souvent (jusqu'à faire
échouer la tâche, y compris sur un 429 "Too many connections") alors que le
téléchargement complet de la même archive, au même moment, passait en
quelques secondes sans erreur. `integrations.assemblee_nationale.
iter_amendements()` l'écrit en flux dans un fichier temporaire (jamais
entièrement en mémoire), et lève `ArchiveTronquee` (retentée comme une
erreur réseau) si le fichier reçu est plus court que son `Content-Length`.
Pour ne pas télécharger ces ~300 Mo chaque jour pour rien, la tâche
planifiée ne considère que les scrutins sans exposé du dernier mois
(`JOURS_RECHERCHE_EXPOSES`) : rien n'est téléchargé un jour sans nouveau
scrutin-amendement.

### Lois et titres des scrutins du Parlement européen

Jusqu'au 2026-10-02, un scrutin européen portait le libellé brut de la
source ("A10-0272/2025 - Tomislav Sokol - Après le considérant 22 - Am 247")
et aucune `Loi` : illisible pour un citoyen, introuvable par mot-clé, et
`/lois/` vide côté européen. Choix retenus avec l'utilisateur :

- **Une `Loi` par procédure européenne**, législative ou non (règlements et
  directives, mais aussi résolutions, rapports d'initiative...) : même
  logique que l'AN, où chaque texte examiné a sa Loi ; les résolutions sont
  souvent ce qui intéresse le plus. `Loi.identifiant_source` est la
  référence de la procédure ("2025/0102(COD)"), dont le type entre
  parenthèses donne le libellé affiché (`Loi.type_procedure`, sans champ
  dédié) ; lien vers la fiche de l'Observatoire législatif (OEIL).
- **Titre "<intitulé du texte> — <partie votée>"** ("Médicaments critiques —
  amendement 247 (après le considérant 22)") : autonome dans les listes, et
  la recherche par mot-clé trouve enfin les votes européens. Le libellé brut
  reste dans `Scrutin.description`, affiché comme référence officielle sur
  la fiche ; sur la fiche de sa loi, le scrutin n'affiche que la partie
  votée (`Scrutin.titre_dans_loi`). Vote final : suffixe " — vote final"
  (`SUFFIXE_VOTE_FINAL_UE`), reconnu par `Q_VOTE_ENSEMBLE` comme le "vote sur
  l'ensemble" des formulations AN/Sénat. L'accord provisoire trouvé avec le
  Conseil ("A10-0131/2026 - Matteo Ricci - Accord provisoire - Am 18") est
  déposé comme un amendement unique, mais l'adopter adopte le texte : il
  devient "vote final sur l'accord provisoire". C'est souvent le seul vote
  d'adoption du texte ; sinon il s'ajoute au vote final antérieur sur la
  proposition de la Commission, comme une lecture de plus.
- **Lien de vérification** (`Scrutin.url_source`) : le procès-verbal
  "Résultat des votes par appel nominal" de la séance
  (`pe.url_votes_nominaux`, construit depuis la date). Le PE n'a pas de page
  publique par vote : celle-ci liste tous les votes nominatifs de la séance,
  avec les votants de tout l'hémicycle par groupe. Ses ancres par vote
  (`titlediv<n°>`, le numéro de notre identifiant) ne déplient pas le vote
  visé : la fiche scrutin explique comment le retrouver (libellé brut,
  filtre "Pays").
- **Votes de procédure** sans document ("Ordre du jour de mardi - Demande du
  groupe Renew - Moyen-Orient") : gardés tels quels, sans Loi. De même pour
  les votes sur une nomination ("Élection de la Commission").
- **Sous-procédures** (depuis le 2026-10-04) : un rapport intérimaire
  ("2025/0571R(APP)", suffixe R) ou la résolution non législative qui
  accompagne une approbation d'accord ("2024/0260M(NLE)", suffixe M) a sa
  propre référence et sa propre fiche à l'OEIL. Choix de l'utilisateur :
  **une Loi par sous-procédure**, comme pour toute procédure, plutôt qu'un
  rattachement à la procédure principale. Ainsi le "vote sur l'ensemble" de
  chaque fiche reste sans ambiguïté, au prix de deux pages distinctes pour
  l'approbation d'un accord et sa résolution. Le suffixe donne le libellé
  ("Rapport intérimaire", "Résolution", `Loi.TYPES_SOUS_PROCEDURE_UE`), qui
  prime sur le type entre parenthèses. Avant, `pe.RE_PROCEDURE` refusait ce
  suffixe et leurs votes restaient sans Loi.
- **Amendements au budget annuel** votés sans document ("Projet de budget
  général de l'Union européenne pour l'exercice 2026 - toutes sections -
  08 04 01 - Am 363") : rattachés à la Loi de la lecture du budget du même
  exercice ("Budget général de l'Union européenne pour l'exercice 2026 –
  toutes sections", procédure BUD), retrouvée par son intitulé
  (`exercice_amendement_budget_pe`, `_ResolveurLoisPE`). Si cette Loi
  n'existe pas encore, l'amendement reste sans Loi jusqu'au prochain
  enrichissement.

**Sources** : l'item de vote d'une séance (`/meetings/{id}/vote-results`,
déjà lu par l'import) donne l'intitulé court du point de l'ordre du jour et
les références des documents votés, parfois la procédure
(`pe.contexte_item_vote`) ; sinon la procédure se lit sur le document voté
(`/plenary-documents/{id}`, puis `/procedures/{id}` pour sa référence
typée, `pe.procedure_du_document`). Les documents du Conseil (`C10-...`) sont
absents de `/plenary-documents` (404), mais leur item cite la procédure. Le
découpage du libellé brut en partie votée (`partie_votee_pe`) suit des règles
établies sur les 5 928 scrutins de la mandature, qui les classent tous
(amendement, vote final, procédure, autre).

**Rattrapage** : `enrichir_scrutins_parlement_europeen` (manuelle, voir
README) reparcourt les séances pour les scrutins importés avant, sans
redemander chaque décision ; l'import quotidien enrichit les nouveaux. Un
document déjà rattaché n'est plus jamais réinterrogé (`_ResolveurLoisPE`
relit les rattachements en base).

**Limite** : comme ailleurs sur le site, les décomptes pour/contre d'un
scrutin européen ne portent que sur les élu·es français·es (seul·es
importé·es), pas sur l'ensemble de l'hémicycle. Les fiches scrutin et loi
européennes le précisent explicitement depuis le 2026-10-02 ; importer les
eurodéputé·es des autres États membres est noté en chantier ("Reste à
faire").

### Synthèse officielle des textes adoptés par le Parlement européen

La fiche d'une loi européenne affiche, repliée, la synthèse du texte adopté
publiée par l'Observatoire législatif du Parlement (OEIL) : un texte rédigé
par le Parlement, reproduit tel quel (même principe que les exposés
sommaires de l'AN, jamais de résumé généré). Elle commence par le résultat
du vote de tout l'hémicycle, là où le site ne compte que les eurodéputés
français.

- **Seule source de résumés** : l'API open data du PE ne donne que les
  titres et le texte adopté intégral (PDF, DOCX) ; l'OEIL n'a pas d'API, on
  lit ses pages HTML (`integrations/oeil.py`) : la fiche de procédure donne
  l'identifiant de la synthèse, puis la page de la synthèse son texte,
  converti en texte brut.
- **Une seule synthèse, celle du texte adopté** (la dernière lecture s'il y
  en a plusieurs), dans `Loi.synthese` : pas celles de la proposition ou du
  rapport de commission, qui décrivent un texte que le Parlement a ensuite
  modifié. Sans synthèse publiée, rien ne s'affiche.
- **Publiée une à quatre semaines après le vote** : l'import quotidien
  (`importer_syntheses_parlement_europeen`, 10h45) redemande chaque jour les
  lois votées dans les `FENETRE_SYNTHESES_PE_JOURS` derniers jours qui n'en
  ont pas encore. Une synthèse posée n'est plus redemandée.
- **Pas de synthèse** pour les budgets annuels (BUD, BUI) ni, sauf
  exception, pour les actes délégués (DEA) : l'OEIL n'en rédige pas.

### Répartition des votes par parti : tableau à barres, alphabétique par défaut

La fiche scrutin présente la répartition en **tableau** : une ligne par parti
(parti de l'élu au jour du scrutin), avec pour, contre, abstention, absent
et effectif en chiffres, et sous chaque sigle une barre horizontale empilée
qui ne montre que les proportions. Le tableau est trié par ordre
alphabétique des sigles, ordre neutre, et triable par colonne
(`?tri_partis=`, distinct du tri des votes).

Au-dessus, une section **Hémicycle** : un point par élu, coloré selon son
vote, les groupes placés de la gauche à la droite selon
`Parti.position_politique`, comme dans la salle. SVG calculé côté serveur
(`apps/site/hemicycle.py:disposer_sieges`, sans dépendance) : le nombre de
rangs est le plus petit qui loge tous les sièges, chaque rang reçoit une
part proportionnelle à sa longueur, et les sièges sont attribués par angle,
si bien que chaque groupe occupe une part de l'hémicycle sur tous les rangs.
L'hémicycle compte tous les sièges de la chambre (`SIEGES_PAR_CHAMBRE`, AN
et Sénat) : un par vote, un par membre d'un groupe à la date du scrutin sans
vote recensé (l'AN ne nomme pas les absents, une motion de censure que ses
votants), puis des sièges vides. Pour les eurodéputés français, un siège
par vote, les absents étant déjà déduits. Une info-bulle (Alpine) donne
l'élu, son parti, son vote et son numéro de siège au moment du vote
(`Vote.siege`, lu dans la source : `numPlace` à l'AN, `siege` au Sénat ;
rempli au prochain import des votes). Le vote par délégation
(`Vote.par_delegation`, `parDelegation` des votants AN) est signalé en
toutes lettres dans la liste des votes, filtrable, et par un cercle évidé
dans l'hémicycle ; null quand la source ne le publie pas (Sénat, Parlement
européen), pour ne pas affirmer un vote en personne. Au-dessus, la barre du résultat d'ensemble,
même modèle que la fiche élu. Un histogramme vertical l'a précédé, abandonné :
chiffres visibles seulement au survol (donc ni au clavier ni au lecteur
d'écran), proportions difficiles à comparer d'un parti à l'autre, sigles
illisibles quand les groupes sont nombreux. Chaque parti et chaque position
est un lien qui filtre la liste des votes, paginée et triable comme les
autres listes du site (`ScrutinDetailView`, `ListePagineeMixin`).

Un ordre gauche-droite n'existe dans aucune source open data (ni l'AN ni le
Sénat ne classent leurs groupes sur un axe politique) : ajout de
`Parti.position_politique` (`SmallIntegerField`, -100 = extrême gauche, 0 =
centre, 100 = extrême droite), saisi manuellement dans `/admin/`
(`PartiAdmin.list_editable`), pré-rempli par deux migrations de données —
`apps/partis/migrations/0006_seed_position_politique.py` pour les sigles de
groupes parlementaires français usuels dont le code correspond au sigle
affiché (16e/17e législature AN, Sénat), et
`0007_seed_position_politique_senat.py` pour les groupes Sénat dont
`Code_du_groupe_politique` (ODSEN_HISTOGROUPES) est un code interne
historique jamais renommé (ex: "UMP" pour l'actuel groupe "Les
Républicains", voir "Connecteur Sénat" ci-dessus) — classement politique
usuel, à ajuster librement, pas une donnée officielle. Un parti absent de
ces deux migrations démarre à 0 (centre) plutôt que d'être exclu du
graphique.

**Limite connue de ces deux migrations, pas corrigée** : `Parti.objects.
filter(sigle=...).update(...)` ne touche que des lignes déjà en base au
moment du `migrate` — sur un déploiement neuf où `migrate` précède tout
import (l'ordre normal), ce sont des no-op silencieux, la position
politique par défaut (0) restant en place jusqu'à un ré-import ultérieur ou
une correction manuelle via l'admin. A fonctionné pour l'AN sur ce projet
par coïncidence de calendrier (0006 écrite après que les `Parti` AN
existaient déjà en base) ; à garder en tête si des positions inattendument
à 0 sont constatées après une réinstallation complète.

Les barres sont en CSS pur (flexbox, `flex-grow` = nombre de votes), sans
librairie JS de graphiques — cohérent avec le choix "pas de pipeline de
build" du front-end (voir plus haut).

### Bug réel corrigé : un parti sans aucun vote enregistré disparaissait du graphique

Signalé par l'utilisateur (2026-08-04) : sur la fiche d'une motion de censure
(2020-03-03, 15e législature), "Les Républicains" (104 membres à cette date)
était totalement absent du graphique alors que la source officielle AN le
liste bien (sans données de vote non plus). Confirmé **pas un problème de
données** : `Vote` et l'import restent corrects — c'est la source AN
elle-même qui, pour une motion de censure (article 49 alinéa 3), ne nomme
individuellement QUE les signataires/soutiens de la motion, jamais les
groupes qui n'y participent pas (aucune donnée "contre" n'existe pour ce
type de scrutin, par convention constitutionnelle : seul le seuil de "pour"
compte). Vérifié en comparant directement à `assemblee-nationale.fr/dyn/15/
scrutins/2707` : LR y est listé (104 membres) mais avec zéro donnée de vote,
exactement comme dans notre base.

**Le vrai bug était dans `ScrutinDetailView.get_context_data()`** :
`compteur_par_parti` (un `defaultdict`) n'était peuplé qu'en itérant les
`Vote` du scrutin — un parti avec zéro `Vote` n'y obtenait donc jamais de
clé, et disparaissait purement et simplement du graphique au lieu d'y
apparaître avec un simple repère d'effectif à 0 vote (le mécanisme "effectif
mobilisable" existait déjà précisément pour ce cas, mais ne s'appliquait
qu'aux partis ayant déjà au moins un vote). Mesuré avant correctif, pas isolé
à ce seul scrutin ni aux seules motions de censure : sur un échantillon
aléatoire (60 scrutins/législature, seuil effectif ≥ 10 membres dans la
chambre du scrutin), **28 à 68 % des scrutins de chaque législature AN
(14e à 17e incluse) avaient au moins un parti significatif ainsi masqué** —
concentré mais pas limité aux motions de censure (66/66 affectées), un
groupe suivant sa consigne de vote sans aucune dissidence/absence nommée
peut produire le même symptôme sur un scrutin "normal", à toute époque.
Aucun cas trouvé côté Sénat sur l'échantillon testé.

Corrigé en deux temps dans la même fonction : (1) tout parti ayant un
effectif non nul à la date du scrutin **dans la chambre du scrutin** reçoit
désormais une entrée dans `compteur_par_parti` même à 0 vote (repère
d'effectif seul, barre invisible — déjà géré nativement par le template,
`{% widthratio x 0 100 %}` renvoie "0" plutôt que de lever une exception) ;
(2) le calcul de l'effectif lui-même a été restreint à
`elu__chambre=scrutin.chambre` — auparavant non filtré, ce qui gonflait à
tort l'effectif affiché des sigles partagés entre AN et Sénat (ex: "SOC",
"NI", voir section badges AN/Sénat ci-dessus) avec des élus qui ne peuvent de
toute façon pas voter sur ce scrutin.

## Élus territoriaux (`apps.elus_territoriaux`) : Répertoire National des Élus

En plus des élus nationaux/européens (`apps.elus.Elu` : députés, sénateurs,
eurodéputés), le site couvre les élus territoriaux (maires, conseillers
municipaux/communautaires-EPCI/départementaux/régionaux) via un modèle séparé,
`apps.elus_territoriaux.EluTerritorial`.

**Pourquoi un modèle séparé plutôt qu'une extension de `Elu`** : la forme du
mandat diffère structurellement (rattachement à une collectivité — commune,
EPCI, département, région — plutôt qu'à une chambre AN/SENAT/UE), la source
est différente (RNE plutôt que les archives AN/Sénat), et il n'y a pour
l'instant aucune position de vote associée (le RNE couvre l'identité et le
mandat, pas les délibérations des conseils municipaux/départementaux/
régionaux). Le schéma reste néanmoins compatible avec un ajout futur de
scrutins locaux : le jour où une source de données de vote existerait pour un
échelon territorial, la bonne approche serait d'ajouter une paire
`Scrutin`/`Vote`-like propre à `apps.elus_territoriaux`, pas un lien
générique/polymorphique anticipé aujourd'hui sans besoin concret.

**Source : RNE (Répertoire National des Élus), Ministère de l'Intérieur**,
dataset `repertoire-national-des-elus-1` sur data.gouv.fr — vérifié comme la
source officielle (attention : d'autres jeux de données du même nom existent
sur data.gouv.fr, republiés sans autorité par de petites communes ou
intercommunalités ayant simplement moissonné/rechargé le même contenu dans
leur propre portail OpenDataSoft ; seul celui publié par l'organisation
"Ministère de l'intérieur" fait foi). Voir
`integrations/repertoire_national_elus.py` pour le détail des 4 fichiers CSV
couverts (conseillers municipaux, communautaires/EPCI, départementaux,
régionaux) et de ceux volontairement exclus (fichier "maires" séparé,
redondant avec les conseillers municipaux ; conseillers d'arrondissement ;
assemblées de Corse/Guyane/Martinique ; Français de l'étranger ; PE/Sénat/AN
déjà couverts par `apps.elus`).

Comme pour les contours de circonscriptions législatives
(`integrations/circonscriptions_legislatives.py`), les 4 fichiers sont
référencés par leur **permalien data.gouv.fr**
(`https://www.data.gouv.fr/api/1/datasets/r/<uuid-de-la-ressource>`), qui
redirige vers le fichier réellement hébergé (chemin horodaté, changeant à
chaque republication trimestrielle) — le RNE republie in-place sous le même
identifiant de ressource à chaque trimestre, donc pas besoin de résoudre
l'URL dynamiquement via l'API dataset à chaque exécution de tâche.

**Limitations structurelles de la source, assumées** :

- **Aucun identifiant stable par élu** (contrairement au `PA-xxx` de l'AN ou
  aux identifiants du Sénat) : la clé de rapprochement (`identifiant_source`)
  est un hash sha1 construit à partir de l'échelon, d'un code géographique
  pertinent (commune, EPCI+commune de rattachement, canton, ou section
  départementale) et de l'identité normalisée de l'élu (nom, prénom, date de
  naissance). Deux homonymes stricts (même nom/prénom/date de naissance, même
  collectivité) produiraient la même clé et seraient fusionnés à tort — cas
  extrêmement rare, non rencontré à ce jour, accepté sans mécanisme de
  détection dédié.
- **Aucune date de fin de mandat** dans la source : conformément à la
  convention du projet (jamais de suppression, voir `apps.votes`/
  `apps.scrutins`), un élu absent d'un import ultérieur n'est ni supprimé ni
  désactivé automatiquement. Le champ `EluTerritorial.derniere_vue_le`
  (positionné explicitement par chaque tâche d'import, jamais `auto_now`)
  permet de repérer plus tard, si besoin, les lignes devenues obsolètes
  (absentes des N derniers imports mensuels) sans qu'un mécanisme de
  désactivation automatique ait été implémenté cette itération.
- **Aucune nuance politique** dans les 4 fichiers couverts ici (contrairement
  aux données parlementaires AN/Sénat) : `EluTerritorial` n'a donc pas de
  relation vers `apps.partis.Parti`.
- Deux formats de code géographique **incompatibles** cohabitent dans le RNE
  et ne doivent pas être confondus : le "code du département" classique
  ("01", "2A"...) des fichiers communal/EPCI/départemental, et le "code de la
  section départementale" du fichier régional, qui omet le zéro de tête (ex:
  "1" et non "01" pour l'Ain) — stockés dans des champs distincts
  (`departement_code`/`nom` vs `section_departementale_code`/`nom`) plutôt que
  fusionnés, pour éviter un mauvais rapprochement silencieux.
- **Un index par clé de rattachement** (`echelon` + `commune_code`,
  `epci_siren`, `departement_code` ou `region_code`, voir
  `EluTerritorial.Meta.indexes`) : ce sont les filtres de la résolution d'un
  point et des fiches territoire de la carte (`apps/site/views/`). Sans eux,
  chaque filtre relisait la table entière, plusieurs fois par clic. La
  recherche par nom (`unaccent__icontains`) n'en profite pas : un index
  trigramme supposerait une fonction `unaccent` IMMUTABLE, que PostgreSQL ne
  fournit pas.

**Périmètre lors de cette livraison (2026-09-06)** : couche données
uniquement (importé + `admin.py` + API DRF lecture seule sous
`/api/elus-territoriaux/`), sans page front-end `apps.site`. **Front-end
livré le lendemain** (2026-09-07) — voir "Recherche d'élus par
circonscription (adresse ou carte)" ci-dessous, section "Extension aux élus
territoriaux".

### Contact des élus territoriaux : `CollectiviteTerritoriale` (Annuaire DILA)

Besoin : permettre à un citoyen de contacter rapidement son élu territorial.
Le RNE (ci-dessus) ne fournit **aucun contact individuel par élu** — c'est
une limitation de la source, pas un choix d'implémentation. La seule donnée
de contact disponible en open data à cette granularité est celle de
l'**institution** (mairie, EPCI, conseil départemental, conseil régional),
pas un email nominatif par élu — accepté comme limitation structurelle
(discuté et validé avec l'utilisateur).

**Source : Annuaire de l'administration — Base de données locales (DILA,
service-public.gouv.fr)**, dataset data.gouv.fr
`service-public-gouv-fr-annuaire-de-ladministration-base-de-donnees-locales`.
Republié quotidiennement sous forme d'une archive tar.bz2 unique
(`https://lecomarquage.service-public.gouv.fr/donnees_locales_v4/all_latest.tar.bz2`,
~364 Mo compressés) contenant un JSON `{"service": [...]}` couvrant tous les
guichets publics locaux (mairies, gendarmeries, préfectures, trésoreries...).
`integrations/annuaire_administration.py` ne retient que 4 valeurs de
`service.pivot[].type_service_local` : `mairie`, `epci`, `cg` (conseil
départemental), `cr` (conseil régional) — les seules correspondant à un
échelon `EluTerritorial`. Lu de bout en bout en streaming (téléchargement +
décompression tar.bz2 + parsing JSON incrémental via `ijson`) : le fichier
source est trop volumineux pour être chargé entièrement en mémoire alors
qu'on n'en garde qu'une fraction.

**Modèle séparé `CollectiviteTerritoriale`** plutôt que des champs
dénormalisés sur `EluTerritorial` : une collectivité a un seul contact
partagé par tous ses élus (les dupliquer sur chaque conseiller serait
redondant), et ce découplage permet de requêter les collectivités
indépendamment des élus (ex: "tous les élus de cette collectivité"), même
principe que `apps.partis.Parti` pour `Elu`. `EluTerritorial.collectivite`
(FK nullable) est peuplée par une tâche de rattachement séparée
(`rattacher_elus_territoriaux_a_leur_collectivite`), jamais par les tâches
d'import RNE ni DILA elles-mêmes — même idiome que le rattachement
`Scrutin.loi` via `voteRef` (apps.scrutins, voir plus bas) : la DILA et le
RNE sont deux sources indépendantes, sans dépendance d'ordre entre leurs
imports respectifs.

**Rapprochement RNE <-> DILA par échelon** :
- COMMUNE/EPCI : direct, sur `commune_code`/`epci_siren` (identiques entre
  les deux sources, vérifié empiriquement).
- DEPARTEMENT/REGION : la DILA ne donne que le code INSEE de la commune où
  **siège** le conseil (pas un code département/région direct) — résolu via
  `CommuneReferentiel` (departement_code/region_code de cette commune
  siège) avant rapprochement avec `EluTerritorial.departement_code`/
  `region_code`. Seule la tâche de rattachement fait cette résolution : les
  fonctions de mapping pures de `apps.elus_territoriaux.tasks` (DILA comme
  RNE) restent sans accès ORM, par convention du projet.

**Couverture DILA, mesurée sur le premier import réel (2026-09-08)** :
37 168 `CollectiviteTerritoriale` (35 796 mairies, 1 253 EPCI, 102 conseils
départementaux, 17 conseils régionaux). Une estimation préalable basée sur
un mirroir tiers daté (2022) laissait craindre une couverture très faible
pour DEPARTEMENT/REGION (~97/101, ~16/18 organismes) — la source officielle
à jour s'est révélée bien plus complète que ce mirroir. Résultat mesuré
après `rattacher_elus_territoriaux_a_leur_collectivite` : 100,0 % des élus
COMMUNE/EPCI/REGION rattachés à une collectivité, 97,2 % pour DEPARTEMENT
(3 913/4 025) — importée telle quelle plutôt que complétée par une liste
curée manuelle (décision utilisateur explicite) : les quelques élus non
rattachés voient un état vide explicite sur leur fiche, pas une erreur.

**Fiche élu territorial** (`site/elu_territorial_detail.html`,
`/elus-territoriaux/<slug>/`) : n'existait pas avant cette fonctionnalité
(`_elus_territoriaux_resultat_fragment.html` n'affichait que nom + fonction,
sans lien). `EluTerritorial.slug` construit `slugify(prenom-nom)` + un
suffixe tiré de `identifiant_source` (déjà unique) plutôt que le suffixe
incrémental testé en base utilisé par `Elu.slug` : cette table couvre
potentiellement 500 000+ conseillers municipaux, une boucle d'existence par
ligne aurait été bien trop lente à la fois sur la migration de backfill et
à chaque import mensuel.

## Taux de présence : encart "Focus" sur la fiche élu, AN/UE (déduit) et Sénat (officiel)

Ni l'AN ni le Parlement européen ne publient de liste exhaustive des élu·es
absent·es d'un scrutin nominatif — leur seule catégorie officielle proche
(`nonVotants` côté AN) est étroite et essentiellement procédurale (voir "Bug
réel corrigé" ci-dessus pour un exemple du même ordre de limite de source).
La fiche élu affiche donc, pour l'AN et le Parlement européen, un second
encart "Focus <législature/mandature>" avec un taux de présence **déduit par
complément**, présenté comme indicatif et jamais comme une donnée officielle
(note explicite dans chaque encart). Le Sénat, vérifié après coup (voir plus
bas), s'est avéré structurellement différent : son encart "Focus" affiche un
taux **officiel**, pas déduit.

**Le calcul diffère structurellement entre les deux chambres** :

- **AN** (`apps.site.views.presence._absences_deduites_an`/`_taux_absence_moyen_an`) :
  calculé à la volée (anti-jointure bornée à l'élu affiché, puis une requête
  groupée par date de mandat pour la moyenne de l'Assemblée), **jamais
  stocké en base**. Matérialiser ce complément pour toute la 17e législature
  représenterait à lui seul plus de lignes `Vote` que l'ensemble du jeu de
  données actuel (plusieurs millions) — hors de proportion avec le seul
  usage d'un compteur agrégé par fiche. "Présent" y signifie "recensé par la
  source d'une façon ou d'une autre" (pour/contre/abstention **ou**
  `nonVotants`) : la catégorie officielle, même si elle ne couvre pas la
  non-participation ordinaire, reste un signalement réel de la source, pas
  une absence totale de trace.
- **Parlement européen** (`apps.site.views.presence._taux_presence_moyen_ue`) : le
  complément est **déjà matérialisé en `Vote`** à l'import
  (`apps.votes.tasks.votants_absents_par_complement`, voir modèle de
  données ci-dessus, `Vote.absence_deduite`) — volumétrie bien plus faible
  (~81 élus, quelques milliers de scrutins) qui rend ce stockage
  raisonnable. Le calcul du taux se réduit donc à une simple agrégation sur
  les `Vote` existants, sans anti-jointure ni regroupement par date de
  mandat. Ici, "présent" ne peut signifier que "réellement recensé
  pour/contre/abstention par la source" : contrairement à l'AN, il n'existe
  aucune catégorie officielle distincte d'absence à côté de laquelle le
  calcul par complément viendrait s'ajouter — tout non-recensement est par
  construction `ABSENT` déduit.

**Choix délibéré (discuté avec l'utilisateur avant codage, voir
`feedback-ask-before-data-tradeoffs`) : un encart "Focus 10e mandature" UE
séparé de l'encart général "Scrutins"**, alors même que les deux affichent
aujourd'hui exactement les mêmes chiffres — une seule mandature UE étant
importée à ce jour (voir "Reste ouvert" plus bas), contrairement à l'AN où
l'encart général agrège 4 législatures (14e-17e) et où le "Focus" isole donc
une période réellement différente. Retenu pour deux raisons : cohérence
visuelle avec la fiche AN, et absence de retouche nécessaire le jour où une
mandature UE antérieure (9e) serait importée — l'encart général et le
"Focus" divergeraient alors naturellement, sans réorganisation de template.
`integrations.parlement_europeen.MANDATURE` (miroir de
`integrations.assemblee_nationale.LEGISLATURE`) évite de figer "10e" en dur
dans le template.

### AN : présence aux scrutins solennels, à côté du taux global

**Constat (2026-09-23)** : un député affichait "91 % de présence aux votes"
dans sa communication quand sa fiche indiquait 39,9 %. Les deux sont
justes : son chiffre porte sur les **scrutins publics solennels** (32/35 sur
l'année 2025), le nôtre sur **tous** les scrutins publics, dont l'immense
majorité sont ordinaires (amendements, articles, à toute heure des débats :
~25 % de participation moyenne). Sans les deux côte à côte, un visiteur
conclut que l'un des deux chiffres est faux.

**Choix** : importer le type de scrutin (`typeVote.codeTypeVote` de la
source AN) dans `Scrutin.type_scrutin` — ordinaire (SPO), solennel (SPS), à
la tribune (SAT, 14e législature), motion de censure (MOC), Congrès (SSG) —
et ajouter à l'encart "Focus" AN la présence aux scrutins solennels
(`_participation_solennels_an`, même déduction par complément, même
période : législature courante depuis le début du mandat) avec la moyenne
de l'Assemblée (`_taux_absence_moyen_an(types_scrutin=...)`, ~85 %). Le
code prime sur le libellé de la source : les motions de censure des
15e/16e y sont libellées "scrutin public solennel". Les motions de censure
sont exclues de ce taux : seuls les votes "pour" y sont recensés, ne pas y
figurer n'est pas une absence. Le type est aussi affiché sur la fiche
scrutin. Sénat et Parlement européen : blank (le Sénat a déjà un taux de
présence officiel).

Le chiffre d'un·e élu·e peut rester différent du nôtre selon la période
qu'il ou elle retient (session, année civile) : nous affichons la législature
entière, sans choisir de fenêtre plus flatteuse.

**Pourquoi pas au Parlement européen ni au Sénat (étudié le 2026-09-23,
abandonné)** : le PE ne publie aucun type de scrutin (tous ses votes sont
des appels nominaux). Un classement par libellé (vote final / amendement /
procédure) couvrait pourtant 100 % des votes de la 10e mandature, mais la
présence y est la même quelle que soit la nature du vote (votes finaux
88,2 %, amendements 88,6 %, taux global 88,4 %) : tous les votes d'une
journée ont lieu d'un bloc, à "l'heure des votes", pas au fil des débats
comme à l'AN. Le taux global affiché est donc déjà celui qu'un·e
eurodéputé·e citerait. Au Sénat, ni les pages de scrutin, ni la liste de
session, ni l'export JSON ne distinguent de scrutin solennel (la base
"dosleg" de data.senat.fr n'a pas été vérifiée), et le taux affiché y est
déjà officiel.

### Sénat : `n` (non-votant) est une catégorie officielle complète, pas une limite de source

Contrairement à l'AN, vérifié empiriquement (session du 2026-09-05) avant
d'écrire le moindre code, en comptant le nombre de `Vote` (toute position
confondue) par scrutin Sénat déjà en base : **347 ou 348 sur la quasi-
totalité des 1 594 scrutins avec export de votes, jamais moins**. C'est un
relevé de présence exhaustif à chaque scrutin (chaque sénateur·rice en
fonction y est nommément recensé·e, `n` compris), pas une catégorie étroite
comme le `nonVotants` de l'AN (qui ne nomme quasiment que la présidence).
Conséquence directe : le taux de présence Sénat ne nécessite **aucun calcul
par complément** — `apps.site.views.presence._taux_presence_moyen_senat` est une
simple agrégation sur les `Vote` déjà en base, et l'encart correspondant
n'affiche jamais la réserve "déduit"/"pas une donnée officielle" utilisée
pour l'AN et l'UE. Le label "Absent" du panneau général "Scrutins" est
maintenant qualifié "(officiel)" pour l'AN **et** le Sénat (plus seulement
l'AN), avec un texte explicatif distinct par chambre (catégorie étroite côté
AN, relevé complet côté Sénat).

**"Focus triennat en cours" plutôt qu'une notion de législature/mandature**
(choisi avec l'utilisateur) : le Sénat n'a pas d'équivalent
`AN.LEGISLATURE`/`PE.MANDATURE` — il se renouvelle par moitié tous les 3 ans,
et `integrations.senat.SESSIONS` est parcourue en bloc par les tâches
d'import, sans notion de "session courante" isolée dans le code existant
(voir plus haut, "Connecteur Sénat"). `integrations.senat.
DEBUT_TRIENNAT_COURANT` (27 septembre 2026, date du dernier renouvellement
partiel ; 24 septembre 2023 pour le triennat précédent) borne l'encart
"Focus" par `Scrutin.date_scrutin` plutôt que par
session — même rôle que `pe.DEBUT_10E_MANDATURE`, mais une comparaison de
date suffit ici (pas besoin de sous-chaîne sur `identifiant_source` comme
pour l'AN, `date_scrutin` étant toujours renseignée côté Sénat). Contrairement
au cas UE (un seul mandature importée, "Focus" et encart général identiques
pour l'instant), ce panneau affiche ici des chiffres réellement différents
de l'encart général "toutes sessions" (depuis 2020) dès qu'un sénateur ou une
sénatrice siège depuis avant le dernier renouvellement — vérifié en réel
(triennat 2023) : 1 594 scrutins "toutes sessions" contre 920 scrutins
"triennat en cours" pour un sénateur élu en 2017.

**Point de vigilance opérationnelle : `DEBUT_TRIENNAT_COURANT` ne se met pas
à jour tout seul.** Comme `an.LEGISLATURE` et `pe.MANDATURE`, c'est une
constante codée en dur, sans aucune détection automatique — elle doit être
mise à jour manuellement dans le code à chaque renouvellement sénatorial
partiel (rythme fixe, tous les 3 ans : fait pour celui de septembre 2026,
**prochaine échéance septembre 2029**), en même temps que l'ajout de la
nouvelle session à `SESSIONS`. Tant que ce n'est pas fait, l'encart "Focus
triennat en cours" désigne à tort l'ancien triennat comme "en cours" : un·e
sénateur·rice réélu·e verrait son "triennat en cours" englober l'ancien
triennat. La date affichée dans le texte de l'encart est lue depuis la
constante (pas recopiée dans le template).

Entre le renouvellement et le premier scrutin public de la nouvelle session
(octobre), l'encart d'un·e réélu·e affiche 0 scrutin et un taux vide :
laissé tel quel volontairement (quelques jours par triennat), choix fait
avec l'utilisateur.

## Fiche élu : biographie, commissions et photo

### Sources, par chambre

Tout vient des fichiers que les imports d'élus téléchargent déjà, sans
saisie manuelle :

- **AN** (archive des députés actifs, AMO10) : naissance (date, ville,
  département ou pays), profession (le code de nomenclature « (47) - » est
  retiré), mail, lien vers la page HATVP (déclarations d'intérêts et
  d'activités), commissions permanentes (organes `COMPER`) avec la qualité
  déclinée selon le genre (« Présidente »). Acteurs et organes sont lus en un
  seul téléchargement (`iter_acteurs_et_organes`).
- **Sénat** (`ODSEN_GENERAL`) : naissance, profession, mail (« Non public »
  devient vide), commission permanente par son seul libellé, qui sert aussi
  de clé (`SENAT:<slug>`). Le dump de repli n'a pas ces colonnes : elles ne
  sont alors pas écrites, et les commissions en base sont gardées, pour ne
  pas effacer ce qu'ODSEN_GENERAL avait donné la veille.
- **Parlement européen** (`/meps/{id}`) : naissance, lieu de naissance,
  mail, adresse de la photo. Pas de commissions (il faudrait résoudre chaque
  organisation par une requête de plus).

`MembreCommission` est un **état courant** : les sources ne publient que les
commissions en cours, chaque import remplace donc toutes les appartenances
des élus de sa chambre (dans une transaction).

**Suppléants : écartés.** L'AN ne donne que l'identifiant du suppléant
(`suppleantRef`) ; son nom n'existe dans l'open data que s'il a lui-même
siégé (archives AMO30 et AMO50 vérifiées), soit une petite minorité des
suppléants. Une information présente sur si peu de fiches a été jugée plus
trompeuse qu'utile.

### Groupes d'études et d'amitié, pages de l'Assemblée

L'archive AMO10 donne aussi les groupes d'études (organes `GE`, et `GEVI` à
vocation internationale) et d'amitié (`GA`). Même principe que les
commissions : état courant, remplacé à chaque import (`MembreGroupe`). La
source liste parfois deux fois un groupe, comme membre et au bureau : la
fonction au bureau l'emporte. Sénat et Parlement européen : non couverts.

Commissions et groupes renvoient vers l'Assemblée
(`/dyn/org/<uid>`, qui redirige vers l'adresse lisible) plutôt que vers une
page interne. Le Sénat n'a pas d'identifiant d'organe dans l'open data, donc
pas de lien.

### Collaborateurs : à la demande, hors des moteurs

L'Assemblée publie les collaborateurs de chaque député (civilité, prénom,
nom) dans son mandat `ASSEMBLEE`. Ce sont des personnes privées :

- **une page à part** (`/elus/<slug>/collaborateurs/`), chargée par htmx à la
  demande et servie avec `X-Robots-Tag: noindex` : les noms ne sont pas dans
  la fiche indexée. Elle n'est pas dans robots.txt, qui empêcherait les
  moteurs de lire cet en-tête ;
- **ni recherche, ni API, ni admin, ni plan du site** ;
- **aucun historique** : la table est vidée et recréée à chaque import, et
  un ancien député n'affiche plus rien. Un nom retiré par la source
  disparaît à l'import suivant.

### Mandats locaux : rapprochement avec le RNE

Ni l'open data des chambres ni le RNE ne partagent d'identifiant.
`rattacher_elus_territoriaux_aux_parlementaires` (chaque jour) relie
`EluTerritorial.elu` au parlementaire en mandat qui a les mêmes **nom, prénom
et date de naissance** (`cle_identite` : casse, accents, tirets et
apostrophes ignorés).

- Sans la date de naissance, les homonymes sont trop nombreux : une identité
  incomplète n'est jamais rapprochée, une clé partagée par deux
  parlementaires non plus.
- Un prénom différent est rejeté (des proches de même nom sont nés le même
  jour), quitte à manquer un prénom d'usage.
- Le RNE ne publie pas de fin de mandat : seules les lignes du dernier import
  de leur échelon sont reliées, et la fiche affiche la date de cet import.
- La fonction est celle du RNE, telle quelle, même si elle paraît
  incompatible avec le mandat national : le site ne juge pas d'un délai de
  démission.
- Lien calculé par le site, donc absent de l'API.

**Intérêts privés et syndicats : écartés.** Les déclarations d'intérêts sont
déjà publiées par la HATVP, vers laquelle la fiche renvoie ; l'appartenance
syndicale est une donnée sensible (RGPD, article 9).

### Liens Wikipédia : par Wikidata, jamais par le nom

Aucune source parlementaire ne donne l'article Wikipédia d'un élu. Wikidata
porte l'identifiant officiel de chaque élu à côté de ses articles :
`importer_liens_wikipedia` (chaque dimanche) lit, pour chaque chambre, tous
les éléments qui ont cet identifiant et un article en français (une requête
SPARQL par chambre, voir `integrations/wikidata.py`), puis les rapproche de
`Elu.identifiant_source` :

- AN : propriété P4123, l'uid sans « PA » ;
- Sénat : P1808, chemin de la page senat.fr terminé par le matricule ;
- Parlement européen : P1186, l'identifiant numérique.

Une recherche par nom aurait confondu les homonymes. Une chambre dont la
réponse est vide n'est pas touchée (panne silencieuse du point d'accès
public, souvent saturé). La fiche AN officielle, elle, n'a pas besoin
d'import : son adresse se déduit de l'uid (`url_fiche_depute`).

### Photo : copie locale servie par le site

Le Parlement européen publie l'adresse de la photo (`img`). L'AN n'en publie
aucune dans l'open data ; elle est reconstruite depuis l'uid du député
(`url_photo_depute`, format carré de la législature courante), choix fait
avec l'utilisateur. Le Sénat n'en publie pas : pas de photo pour les
sénateurs.

La photo n'est **jamais chargée depuis le site d'origine** : une image tierce
enverrait l'adresse IP de chaque visiteur d'une fiche à ce site. La tâche
`importer_photos_elus` (chaque jour, après les imports d'élus) copie l'image
en base, dans `PhotoElu`, et la vue `photo_elu` la sert avec un ETag
(empreinte sha256) et un jour de cache navigateur.

- **En base plutôt que sur disque** : une photo pèse quelques dizaines de
  kilo-octets ; en base, pas de volume à partager entre `worker` (qui écrit)
  et `web` (qui sert), pas de règle Caddy, et les photos suivent les
  sauvegardes de la base. Table à part : les octets ne sont pas lus avec
  chaque `Elu`.
- **Rafraîchissement** : une copie n'est refaite que si l'adresse change ou
  si elle a plus de `DUREE_VALIDITE_PHOTO` ; l'import quotidien ne télécharge
  donc que les nouveaux élus et une petite part des autres. Une source qui
  répond 404 fait retirer la copie ; une image invalide (type, taille au-delà
  de `TAILLE_MAX_OCTETS`) est sautée sans faire échouer les autres.
- Le crédit (« Photo : Assemblée nationale ») est déduit de l'adresse
  d'origine.

## Pourquoi Celery (+ Celery Beat) plutôt qu'un cron classique

Le projet doit importer périodiquement des données depuis des sources externes
(open data Assemblée nationale / Sénat). Un simple cron shell appelant
`manage.py import_xxx` aurait été plus simple à déployer, mais :

- **Visibilité et reprise sur erreur** : Celery journalise l'exécution de chaque
  tâche (succès, échec, temps d'exécution) et fournit une politique de retry
  déclarative (`max_retries`, délai) directement dans le code de la tâche — un
  cron qui échoue silencieusement ne le fait pas nativement.
  Ces conventions sont documentées dans les docstrings de chaque
  `backend/apps/*/tasks.py` et formalisées dans `CLAUDE.md`.
- **Planification pilotable depuis l'admin, sans redéploiement** : avec
  `django-celery-beat` et son `DatabaseScheduler`, les fréquences d'import sont
  des lignes en base (table `PeriodicTask`), éditables dans `/admin/`. Un cron
  système nécessiterait de modifier un fichier de configuration serveur et de
  redéployer pour changer une fréquence.
- **Découplage du cycle de requête HTTP** : `worker` tourne dans son propre
  conteneur, indépendant de `web`. Un import lourd (potentiellement des milliers
  d'élus/scrutins/votes) ne bloque jamais une requête HTTP, contrairement à un
  appel synchrone déclenché depuis une vue.
- **Prêt pour d'autres tâches asynchrones futures** sans nouvelle brique
  d'infrastructure (ex: génération de statistiques agrégées, envoi de
  notifications) : l'infrastructure Celery/Redis est déjà en place.

Contrepartie assumée : une brique d'infrastructure de plus (Redis comme broker,
process `worker` et `beat` à superviser) qu'un simple cron. Pour un unique job
quotidien et un unique environnement, un cron aurait suffi ; le choix de Celery
anticipe la multiplication des tâches d'import (une par source/type de donnée) et
le besoin de les piloter sans redéploiement.

### Planification par défaut : des migrations de données, pas une config statique

Une planification par défaut des tâches d'import (AN, Sénat, Parlement
européen, élus territoriaux) est créée
automatiquement au premier `migrate` (voir README.md, "Import des données
open data", pour le détail des horaires). Techniquement, ce sont des
**migrations de données** (`RunPython`), une par app propriétaire de la
tâche concernée (ex: `apps/elus/migrations/0003_planification_import_elus.py`
pour l'AN, `apps/elus/migrations/0004_planification_import_elus_senat.py`
pour le Sénat), plutôt que le réglage `CELERY_BEAT_SCHEDULE` statique de
Celery :

- **Cohérent avec `DatabaseScheduler`** : ce projet utilise déjà le scheduler
  base de données de `django-celery-beat` (voir ci-dessus), pas le scheduler par
  fichier de Celery — la planification par défaut doit donc, elle aussi, arriver
  en base (table `PeriodicTask`), pas dans `settings.py`.
- **Reproductible et versionné comme le reste du schéma** (voir `CLAUDE.md`,
  "Migrations") : `migrate` sur un environnement neuf recrée la même
  planification, sans étape manuelle dans `/admin/` à répéter à chaque
  déploiement.
- **Réversible et idempotent** : chaque migration utilise `get_or_create` (pas
  de doublon si rejouée) et sa fonction reverse supprime la `PeriodicTask`
  qu'elle a créée (`migrate <app> <precedente>` revient proprement en arrière).
- **Horaires échelonnés entre apps** pour respecter l'ordre de dépendance entre
  tâches documenté dans leurs docstrings (élus → partis → scrutins → votes,
  30-60 min d'écart) : Celery Beat ne garantit aucun ordre d'exécution entre
  deux entrées planifiées à la même heure, il n'y a pas de chaînage explicite
  (`chain`/`chord`) entre ces tâches.
- **Créneaux plutôt que chaînes, décision réexaminée le 2026-10-12** sur les
  durées réelles (`django_celery_results`). Une `chain` arrête la suite au
  premier échec ; or les tâches Sénat échouent *volontairement* quand le
  dump `export_sens` est vide, après avoir importé tout le reste (pour être
  vues), et une chaîne aurait alors privé la nuit des rôles législatifs et
  de la recoloration des cartes. Les créneaux, eux, gardent une large marge :
  la plus longue tâche AN quotidienne tient en quelques minutes dans un
  créneau de 15 à 30. Seul chevauchement constaté : le rattachement mensuel
  des élus territoriaux à leur collectivité (le 1er, près d'une heure)
  déborde sur les imports AN, sans conflit (tables différentes, worker
  multi-processus). À revoir si une tâche approche la fin de son créneau.

Reste éditable ensuite dans `/admin/django_celery_beat/periodictask/` (activer/
désactiver, changer un horaire) sans nouvelle migration : la migration ne fait
que fournir un état par défaut au premier déploiement.

### Recherche sans accent : index trigramme sur une fonction immuable

Les boîtes de recherche (élus, élus territoriaux par nom ou par lieu, lois,
scrutins) cherchent « mot contenu, sans accent ni casse ». Le lookup
`__unaccent` de Django appelle `unaccent()`, déclarée STABLE : PostgreSQL
refuse de l'indexer, et chaque recherche relisait toute la table — environ
0,8 s pour un nom parmi les élus territoriaux, COUNT de la pagination compris.

- **Fonction C `qvq_unaccent_dict(regdictionary, text)`**, la même
  bibliothèque qu'`unaccent()` mais déclarée IMMUTABLE. Créée par le
  superuser (`backend/scripts/prerequis_superuser.sql`) : le rôle `qvq` ne peut
  pas créer de fonction en C.
- **Enveloppe SQL `qvq_unaccent(text)`** (migration
  `elus.0015_recherche_trigramme`), dictionnaire désigné en toutes lettres.
  Écartée : une enveloppe IMMUTABLE autour d'`unaccent()` elle-même, la
  solution courante sans superuser. PostgreSQL ne l'inline jamais (son corps
  est moins stable qu'elle) : 5 fois plus lente par ligne, elle aurait ralenti
  toute recherche trop courte pour un index trigramme (moins de trois lettres,
  en cours de frappe). Celle-ci est inlinée : les index portent directement
  sur `qvq_unaccent_dict(...)`, et une lecture complète coûte un peu moins
  qu'avec `unaccent()`.
- **Lookup `__sans_accent`** (`config/recherche.py`), employé par toutes les
  recherches du site, et **index GIN `gin_trgm_ops`** sur
  `UPPER(qvq_unaccent(champ))`, l'expression exacte que produit
  `__sans_accent__icontains` : nom, prénom et commune des élus territoriaux,
  titre des scrutins. Créés en `CONCURRENTLY` (pas de blocage des écritures).
  Pas d'index sur les autres champs : tables ou échelons trop petits pour en
  avoir besoin, et chaque index trigramme alourdit la réécriture nocturne de
  la table par l'import RNE (35 s de plus pour quatre index, mesuré).

Mesuré le 2026-10-12 sur une copie de la base (page + COUNT) : nom d'élu
territorial 0,8 s → 17 ms, commune 0,5 s → 6 ms, titre de scrutin 0,35 s →
5 ms. Un terme très fréquent (« saint », « amendement ») reste lent, l'index
ne filtrant presque rien, mais ne ralentit pas (0,66 → 0,52 s ; 0,40 →
0,29 s).

### Cache applicatif : Redis (base 1), pour quelques agrégats seulement

Ajouté le 2026-10-11, après mesure : une fois les index de la liste des lois
en place (voir "Date et statut affichés dans la liste des lois"), les pages
restantes au-dessus de ~0,3 s recalculaient à chaque affichage des agrégats
identiques pour tous les visiteurs et qui ne changent qu'aux imports — le taux
d'absence moyen de l'AN (comptage de plus d'un million de votes, ~0,4 s sur
chaque fiche député), ses équivalents Sénat/UE, et les compteurs de l'accueil
(`COUNT(*)` sur les votes et les élus territoriaux). Seuls ces agrégats sont
mis en cache (`config/cache.py`, `memoiser`), pas des pages entières : les
vues renvoient tantôt la page, tantôt un fragment htmx selon `HX-Request`, et
une page en cache devrait être invalidée à chaque import de n'importe quelle
donnée qu'elle affiche.

- **Même Redis que le broker, base distincte** (`CACHE_URL`, base 1 ; broker
  en base 0) : pas de service de plus pour une poignée de clés. La politique
  d'éviction de l'instance reste `noeviction`, celle qui convient au broker
  (une tâche ne doit jamais être évincée) ; sans risque pour le cache, qui ne
  contient que quelques valeurs, toutes avec une durée de vie. Le démarrage
  refuse un `CACHE_URL` égal au broker : vider le cache vide toute sa base.
- **Invalidation** : le cache est vidé dès qu'une tâche Celery du projet
  (`apps.*`) se termine (signal `task_postrun`, `config/celery.py`) — les
  seules écritures de ces données. En succès comme en échec : un import peut
  écrire en base puis échouer volontairement (import Sénat en mode dégradé,
  `DumpSenatVide`), et `task_success` laissait alors un cache périmé jusqu'à
  24 h. Durée de vie de 24 h en simple filet.
- **Panne de Redis** : `memoiser` calcule alors directement, le site reste
  servi (plus lentement) au lieu de renvoyer des erreurs 500.
- **Tests** : cache en mémoire (`LocMemCache`) quand `manage.py test` tourne,
  pour ne jamais lire ni écrire le Redis de production depuis le conteneur de
  test branché sur le réseau de la pile.

### Tâches : exclusives, limitées en durée, alertes par e-mail

Ajouté le 2026-10-12, sur les durées réelles d'un mois d'historique :

- **Exclusivité** (`config/taches.py`, classe de base `TacheExclusive` de
  toutes les tâches via `task_cls`) : verrou consultatif PostgreSQL au nom de
  la tâche. Une deuxième exécution simultanée (lancement manuel pendant la
  planifiée, retry qui rattrape une exécution en cours) s'arrête aussitôt,
  sans échec. PostgreSQL plutôt que Redis : le cache Redis est vidé après
  chaque tâche, et un verrou de session disparaît avec la connexion si le
  processus meurt.
- **Limites de durée** (`CELERY_TASK_SOFT_TIME_LIMIT`/`TIME_LIMIT`) : 3 h,
  puis 3 h 10. La limite douce lève une exception dans la tâche (nettoyage,
  verrou rendu, échec enregistré, alerte) ; la dure tue le processus, filet
  si la douce n'a pas rendu la main (lecture réseau bloquée dans du code C).
  Imports historiques manuels : 12 h (`DUREE_IMPORT_HISTORIQUE`).
- **Alerte par e-mail** (`config/alertes.py`, signal `task_failure`) à
  l'échec définitif d'une tâche, nouvelles tentatives épuisées. Désactivée
  sans `ALERTES_EMAIL`. Envoyée au **relais SMTP interne** (service `smtp`,
  image `boky/postfix`), qui la transmet au SMTP d'OVH (`ssl0.ovh.net:587`,
  STARTTLS obligatoire) avec une boîte du domaine. Pas de serveur mail
  autonome : l'IP du serveur est résidentielle, hors du SPF du domaine (qui
  n'autorise qu'OVH) et classée comme telle par les fournisseurs mail. Un
  relais plutôt que Django branché sur OVH : les identifiants ne vivent que
  dans ce conteneur, et un message attend en file (volume `smtp_file`) si OVH
  est injoignable. Aucun port publié. Un processus tué par la limite dure ou par un
  redémarrage du worker n'émet pas ce signal : sa ligne reste « STARTED »
  dans l'historique.
- **Pas de chaînage** entre tâches : voir « Planification par défaut ».

### Historique d'exécution des tâches : `django-celery-results`, backend `django-db`

`CELERY_RESULT_BACKEND` était initialement Redis (base logique séparée du
broker) : chaque résultat y expirait vite (1 jour par défaut) et n'était
consultable qu'en ligne de commande (`celery result <id>`), ce qui ne
répondait pas au besoin réel — savoir si un import planifié (voir
`backend/apps/*/tasks.py`) a réussi, échoué, ou combien de temps il a pris,
plusieurs jours après coup. `django-celery-results` (backend `"django-db"`)
persiste chaque exécution (tâche, statut, durée, traceback si échec) dans une
table `TaskResult`, avec un admin Django déjà fourni par la lib (`/admin/
django_celery_results/taskresult/`, filtrable par tâche/statut/date) — pas de
vue ni de modèle à écrire côté projet.

- **`CELERY_RESULT_EXTENDED = True`** : sans ce réglage, un `TaskResult`
  n'enregistre que `task_id`/`status`/`result`, sans le nom de la tâche —
  inutilisable pour parcourir une liste d'exécutions dans l'admin.
- **`CELERY_RESULT_EXPIRES = timedelta(days=30)`** : au-delà de borner la
  taille de la table, ce réglage déclenche un effet de bord utile de
  `django-celery-beat` — `DatabaseScheduler.install_default_entries()`
  programme automatiquement une tâche quotidienne `celery.backend_cleanup`
  dès que `result_expires` est renseigné (mécanisme Celery natif, pas propre
  à ce projet). Résultat : une `PeriodicTask` nommée `celery.backend_cleanup`
  apparaît dans `/admin/django_celery_beat/periodictask/` sans qu'aucune
  migration de ce projet ne l'ait créée — normal, pas un bug.

Ce même historique alimente l'« État des données » affiché en bas de chaque
page (`apps/site/views/etat_donnees.py`) : dernier résultat de chaque
`PeriodicTask` active, regroupé par source d'après le nom de la
planification. Chargé par htmx après la page plutôt que calculé à chaque
rendu, et mis en cache jusqu'à la fin de la tâche suivante (le cache est vidé
après chaque tâche, voir « Cache applicatif »). Un import mensuel perd son
résultat avant le suivant (`result_expires`) : la date vient alors de
`last_run_at` de Beat, avec un résultat affiché « non conservé ».

## Pourquoi les secrets Docker plutôt que des variables d'environnement en clair

Les mots de passe PostgreSQL et `SECRET_KEY` (Django) sont montés en fichiers dans
`/run/secrets/` (secrets Docker Compose), pas passés en `environment:` en clair,
pour deux raisons concrètes :

- **`docker inspect` / `docker compose config`** exposent en clair le contenu de
  la section `environment:` d'un conteneur à quiconque a accès au démon Docker. Un
  secret monté en fichier n'apparaît, lui, jamais dans ces sorties — seul le
  *chemin* du fichier y figure.
- **Convention `_FILE` réutilisée côté Django** : `POSTGRES_PASSWORD_FILE` est la
  convention nativement supportée par l'image officielle `postgres` ; on réutilise
  le même nom de variable côté Django (`backend/config/settings.py:get_secret`),
  au lieu d'inventer un mécanisme différent.

Le repli sur une variable d'environnement en clair (`POSTGRES_PASSWORD`,
`DJANGO_SECRET_KEY`) reste possible via `get_secret()`, uniquement pour le confort
du développement local hors conteneur (ex: lancer `manage.py runserver`
directement sur la machine hôte, sans `/run/secrets/` monté).

## Séparation des rôles PostgreSQL : `postgres` (superuser) vs `qvq` (applicatif)

Le service `db` ne définit **pas** `POSTGRES_USER` : ça laisse l'image officielle
bootstrap le cluster avec le rôle superuser standard `postgres`
(`secrets/postgres_password.txt`). Un second secret,
`secrets/qvq_db_password.txt`, sert à créer — via
`docker/postgres/10-init-qvq-role.sh`, monté dans
`/docker-entrypoint-initdb.d/` et exécuté une seule fois au tout premier démarrage
— un rôle applicatif `qvq`, propriétaire de sa seule base `qvq`, sans aucun
attribut privilégié (`\du qvq` ne montre aucun `Superuser`/`Create role`/
`Create DB`). Django, Celery (`worker`/`beat`) et pgAdmin se connectent tous avec
`qvq`, jamais avec `postgres`.

Pourquoi ce n'était pas le cas au départ : définir `POSTGRES_USER=qvq` directement
(première version de ce fichier) ne crée pas un rôle `qvq` *en plus* du superuser
`postgres` — `initdb` bootstrap le cluster avec `qvq` comme rôle superuser
lui-même, et aucun rôle `postgres` n'existe alors. L'application se serait
retrouvée avec les pleins pouvoirs sur toute l'instance (créer/supprimer
n'importe quelle base, tout autre rôle, contourner RLS...), pas seulement sur sa
propre base — contraire au principe de moindre privilège. Corriger ça après coup
nécessite de réinitialiser le volume `postgres_data` : le rôle bootstrap est fixé
à la création du cluster.

Point d'attention non traité ici (délibérément, sur confirmation) : par défaut,
PostgreSQL accorde `CONNECT` à `PUBLIC` sur toutes les bases (y compris
`postgres`/`template1`) — `qvq` peut donc *ouvrir une connexion* à `postgres`,
bien qu'il n'y ait aucun privilège sur les objets qu'elle contient. Un
`REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;` dans le script d'init
durcirait ce point si nécessaire.

### Le secret `qvq_db_password` en mode lecture pour tous

Comme `secrets/pgadmin_password.txt` (voir plus bas), `secrets/qvq_db_password.txt`
est en permissions `644` plutôt que `600` : `10-init-qvq-role.sh` s'exécute dans
`/docker-entrypoint-initdb.d/` en tant qu'utilisateur `postgres` **non-root** (le
conteneur `db` a déjà droppé ses privilèges root à ce stade de l'initialisation),
et ne peut donc pas lire un fichier `600` appartenant à un autre utilisateur.
`secrets/postgres_password.txt`, lui, reste en `600` : il est lu par
`docker-entrypoint.sh` avant ce changement d'utilisateur, encore en root.

## pgAdmin et le secret en mode lecture pour tous

Le service `pgadmin` (outil de développement pour requêter la base, aucune app du
projet n'en dépend) suit la même convention `_FILE` que les autres secrets, mais
`secrets/pgadmin_password.txt` est en permissions `644` (lecture pour tous) alors
que la plupart des autres secrets sont en `600`. Raison technique : l'image
`dpage/pgadmin4` tourne par défaut en tant qu'utilisateur non-root (uid 5050) et ne
peut pas lire un fichier `600` appartenant à un autre utilisateur — contrairement à
`postgres` et à notre image `web`/`worker`/`beat`, qui démarrent en root et peuvent
lire n'importe quel fichier avant, le cas échéant, de changer d'utilisateur. Ce
secret ne protège que la connexion à l'UI pgAdmin (pas le mot de passe du rôle
`qvq`, qui reste à saisir manuellement à la première connexion depuis pgAdmin) : le
risque d'un fichier `644` reste circonscrit à l'accès local à cette machine.

## `pg_hba.conf` custom : scram-sha-256 partout, y compris en local

L'image officielle `postgres` écrit toujours en dur `trust` pour les connexions
`local` (socket Unix) et `127.0.0.1`/`::1` dans le `pg_hba.conf` qu'elle génère —
`POSTGRES_HOST_AUTH_METHOD` ne contrôle que la dernière ligne, celle des
connexions réseau (`host all all all`). Dans ce projet, le port 5432 n'est pas
publié vers l'hôte (pas de `ports:` sur le service `db`), donc ces entrées
`trust` ne sont exploitables qu'en exécutant du code *dans* le conteneur `db`
lui-même — mais on ne veut pas en dépendre pour la sécurité de la base.

`docker/postgres/pg_hba.conf` (versionné) remplace donc entièrement ce fichier
généré : mêmes règles que le défaut de l'image, mais `scram-sha-256` partout. Il
est monté hors de `PGDATA` (`/etc/postgresql/pg_hba.conf`) et le service `db`
passe `command: postgres -c hba_file=/etc/postgresql/pg_hba.conf` pour que
postgres le lise à la place du fichier généré dans le volume — à **chaque**
démarrage, pas seulement à l'initialisation. Un seul mécanisme couvre donc à la
fois le volume déjà initialisé (durcissement immédiat par un simple redémarrage
du conteneur `db`, sans réinitialiser le volume) et un volume vierge en
production (le fichier custom est utilisé dès le premier démarrage, avant même
`docker/postgres/10-init-qvq-role.sh`) : pas besoin d'une logique séparée pour
ces deux cas via `POSTGRES_INITDB_ARGS`.

Conséquence pratique : `docker compose exec db psql -U postgres` (accès direct
en tant que superuser, socket Unix) demande désormais le mot de passe du rôle
`postgres` — plus d'accès sans mot de passe même depuis l'intérieur du
conteneur.

## Pourquoi PostgreSQL 18 monte sur `/var/lib/postgresql` (pas `.../data`)

Depuis la version 18, l'image officielle `postgres` range les données dans un
sous-répertoire versionné (compatible `pg_ctlcluster`) sous le point de montage.
Monter le volume directement sur `/var/lib/postgresql/data` (convention des
versions précédentes) fait échouer l'initialisation. Voir
[docker-library/postgres#1259](https://github.com/docker-library/postgres/pull/1259).

## Réglages PostgreSQL : mémoire, coût des accès, JIT

Jusqu'au 2026-10-11, PostgreSQL tournait avec les défauts de l'image
(`shared_buffers` 128 Mo, `work_mem` 4 Mo, `random_page_cost` 4, JIT actif),
pensés pour une très petite machine, sur un hôte de 23 Go hébergeant d'autres
projets, pour une base de ~1,7 Go. Réglages passés en `-c` dans la
`command` du service `db` (versionnés, appliqués aussi à un volume neuf, là où
`postgresql.conf` vit dans le volume), valeurs volontairement modestes vu le
partage de l'hôte — le détail de chaque valeur est commenté dans
`docker-compose.yml`. Le plus visible était le JIT : ~0,9 s de compilation
sur la requête de `/lois/`, sans gain pour des requêtes courtes ; les index
composites (voir "Date et statut affichés dans la liste des lois") règlent ce
cas précis, `jit=off` évite que la même chose se reproduise ailleurs. Le
conteneur reçoit aussi `shm_size: 256mb` : les requêtes parallèles
échangent par `/dev/shm`, limité à 64 Mo par Docker.

Changer ces réglages impose de recréer le conteneur `db` (`docker compose
up -d db`, quelques secondes d'indisponibilité, le volume de données est
conservé).

## Sauvegarde et vacuum de la base

### Sauvegardes : conteneur dédié plutôt qu'une tâche Celery Beat

Le service `db_backup` (`prodrigestivill/postgres-backup-local`) exécute un
`pg_dump` quotidien de la base `qvq` (compressé, avec rotation automatique —
7 quotidiennes / 4 hebdomadaires / 6 mensuelles, voir commentaire dans
`docker-compose.yml`), écrit dans le volume nommé dédié `db_backups`. Choix
d'un conteneur dédié plutôt que d'une nouvelle tâche `@shared_task` planifiée
via `django-celery-beat` (le mécanisme déjà en place pour les imports, voir
plus haut) : une sauvegarde de base n'est pas une tâche métier (pas de modèle
ni d'app propriétaire) ; l'image utilisée est spécialisée pour cet usage
(rotation par jour/semaine/mois déjà implémentée, testée, pas à réécrire ni
maintenir nous-mêmes) ; et elle suit nativement la convention `_FILE` du
projet pour le mot de passe (`POSTGRES_PASSWORD_FILE`, voir "Pourquoi les
secrets Docker" ci-dessus).

Se connecte avec le rôle applicatif `qvq` (pas le superuser `postgres`) — même
principe de moindre privilège que `web`/`worker`/`beat` : `qvq`, propriétaire
de sa base, a tout ce qu'il faut pour la sauvegarder.

**Stockage local uniquement, choix assumé à ce stade** : les sauvegardes
restent sur ce même hôte (volume Docker séparé de `postgres_data`, mais pas de
réplication hors-site). Ça protège contre une suppression/corruption
accidentelle en base, pas contre une panne totale du disque ou du serveur. Une
réplication hors-site (ex: `rclone`/`restic` vers un stockage objet) est un
chantier distinct, qui nécessite des identifiants vers un stockage externe pas
encore choisi — voir README.md, "État du projet".

Voir README.md, "Sauvegarde et restauration", pour la procédure de
restauration.

### Vacuum : `autovacuum` par défaut, pas de tâche dédiée

PostgreSQL exécute `autovacuum` automatiquement (activé par défaut, vérifié en
production : `autovacuum = on`) — pas de tâche cron/Celery à ajouter pour un
`VACUUM`/`ANALYZE` de routine. Les seuils par défaut (`autovacuum_vacuum_scale_
factor = 0.2`, `autovacuum_analyze_scale_factor = 0.1`) n'ont volontairement
pas été retouchés : l'import des votes (potentiellement plusieurs millions de
lignes, voir "Apps métier" dans `CLAUDE.md`) n'est pas encore implémenté, donc
il n'y a pas encore de table dont le volume/le taux d'écriture justifierait un
réglage par table (`ALTER TABLE ... SET (autovacuum_vacuum_scale_factor = ...)`)
— à revisiter une fois cet import en place et le comportement réel observé
(ex: `pg_stat_user_tables.n_dead_tup`), plutôt que deviner un réglage à
l'avance sans donnée pour le justifier.

## Recherche d'élus par circonscription (adresse ou carte)

Besoin citoyen : retrouver le député et les sénateurs qui représentent un
visiteur, à partir d'une adresse (même partielle : ville, code postal,
département) ou d'un clic sur une carte. Trois choix structurants, absents du
reste du projet jusqu'ici :

**PostGIS + GeoDjango** plutôt qu'un point-in-polygon fait "à la main" en
Python (ex: `shapely`, sans moteur géo côté base) : `django.contrib.gis` dans
`INSTALLED_APPS`, moteur `django.contrib.gis.db.backends.postgis`, image
`postgis/postgis:18-3.6-alpine` pour le service `db` (variante PostGIS de
l'image officielle `postgres:18.4-alpine` déjà en place — mêmes secrets, même
volume, voir "Pourquoi PostgreSQL 18 monte sur `/var/lib/postgresql`"
ci-dessus). Permet des requêtes spatiales natives en SQL
(`Circonscription.objects.filter(geometrie__contains=point)`, voir
`apps.circonscriptions.models.CirconscriptionManager.depuis_point`), pas
seulement pour ce besoin ponctuel si d'autres usages géographiques
apparaissaient plus tard.

**L'extension PostGIS doit être créée par un superuser, pas par `qvq`** :
vérifié empiriquement (`ERROR: permission denied to create extension
"postgis", HINT: Must be superuser`) — l'extension n'est pas "trusted",
contrairement à ce qu'un `CreateExtension("postgis")` dans une migration
Django pourrait laisser penser. `docker/postgres/10-init-qvq-role.sh` (déjà
exécuté en tant que superuser `postgres` au tout premier démarrage, voir
"Séparation des rôles PostgreSQL" ci-dessus) crée donc aussi l'extension sur
la base `qvq`, juste après l'avoir créée : la migration `CreateExtension`
d'`apps.circonscriptions` (exécutée, elle, en tant que `qvq`) devient alors un
no-op idempotent (`CREATE EXTENSION IF NOT EXISTS` ne requiert plus le droit
superuser une fois l'extension déjà présente — vérifié également). **Ce
script ne s'exécute qu'une seule fois, sur un volume `postgres_data` vide** :
une base existante qui bascule vers l'image PostGIS doit donc recevoir cette
commande manuellement une fois (`docker compose exec db psql -U postgres -d
qvq -c "CREATE EXTENSION IF NOT EXISTS postgis;"`) avant `migrate`, sans quoi
la migration échoue avec la même erreur de permission.

**Source des contours** : le jeu de données "Contours géographiques des
circonscriptions législatives" (data.gouv.fr) — vérifié qu'il n'existe **pas**
de contours publiés directement par l'IGN pour ce découpage. Ce jeu republie
des données dont l'autorité réelle est le Ministère de l'Intérieur (voir
`integrations/circonscriptions_legislatives.py`) : 559 circonscriptions
sur 577 — les 539 de métropole et de Corse, plus les 20 de Guadeloupe
(`ZA`), Martinique (`ZB`), Guyane (`ZC`), La Réunion (`ZD`), Mayotte (`ZM`)
et Saint-Pierre-et-Miquelon (`ZS`). Ce jeu agrège des contours de bureaux de
vote dérivés de la BAN, d'où l'absence des collectivités du Pacifique.

**Seconde source, OpenStreetMap, pour 7 circonscriptions** (depuis le
2026-10-04) : Nouvelle-Calédonie (`ZN`, 2), Polynésie française (`ZP`, 3),
Wallis-et-Futuna (`ZW`) et Saint-Barthélemy et Saint-Martin (`ZX`), tracées
dans OSM comme relations `political_division=circonscription_législative`
(voir `integrations/openstreetmap.py`, tâche manuelle
`importer_circonscriptions_outre_mer_depuis_osm`). Aucune source publique
ne les couvre : vérifié sur data.gouv.fr et sur le fond simplifié de l'INSEE
(2022, qui n'en a même que 558). Choix validés avec l'utilisateur :

- **Licence ODbL** : attribution « © contributeurs OpenStreetMap » sur la
  couche de contours de la carte (`carte-circonscriptions.js`), et la couche
  dérivée (servie par l'endpoint des contours) est elle-même sous ODbL. Le
  reste des contours reste sous Licence Ouverte.
- **Géométries réparées et simplifiées à l'import** (~50 m, voir
  `TOLERANCE_SIMPLIFICATION_OSM`) : les tracés OSM sont bien plus fins que
  ceux de data.gouv.fr, et la 1re circonscription de Polynésie est servie
  invalide. Celle-ci englobe aussi de vastes étendues de mer autour des
  Tuamotu (c'est ainsi qu'OSM la trace) : un clic en mer y renvoie son
  député, sans inconvénient.
- **Un sénateur par île à Saint-Barthélemy et Saint-Martin** : une seule
  circonscription législative, mais deux territoires sénatoriaux. Le modèle
  `TerritoireSenatorial` découpe la circonscription par île (chaque partie
  de la circonscription va à la limite communale OSM la plus proche, pour
  que les îlots hors des limites communales soient couverts aussi), et
  `Circonscription.territoire_senatorial(point)` choisit le sénateur à
  afficher. Plutôt qu'un alias qui aurait affiché les deux sénateurs, ou
  aucun. Les autres circonscriptions n'ont pas de `TerritoireSenatorial` :
  leurs sénateurs se retrouvent par `departement_nom`, comme avant.
- **Libellés alignés** : « Polynésie Française » (AN) et « Iles Wallis et
  Futuna » (Sénat) ramenés à « Polynésie française » et « Wallis-et-Futuna »
  par `_ALIAS_DEPARTEMENT` (migration `elus.0014` pour les lignes
  existantes).

**Français établis hors de France : sélecteur de pays, pas de carte**
(depuis le 2026-10-04). Leurs 11 circonscriptions n'ont aucun contour
publié (rien non plus dans OSM ni sur GitHub, vérifié ; les cartes
existantes colorent simplement les pays). Plutôt que de construire des
contours par union de frontières de pays (source de frontières, choix sur
les territoires disputés, géométries continentales lourdes), décision prise
avec l'utilisateur : un sélecteur "Vous vivez à l'étranger ?" sous le champ
d'adresse (`_recherche_circonscription_formulaire.html`), servi par
`RechercheParPaysView`. Un Français de l'étranger connaît son pays de
résidence, qui suffit à déterminer sa circonscription, et le géocodeur IGN
ne trouve de toute façon pas les adresses à l'étranger.

Données en base, pas en code (décision de l'utilisateur, MR suivant la !95
qui les codait en dur) : les 11 circonscriptions sont des lignes
`Circonscription` comme les autres (`ZZ01` à `ZZ11`, `geometrie` nulle, ce
qui les écarte de toute recherche spatiale), donc listées par
`/api/circonscriptions/` avec les 566 autres. Le rattachement des pays est
le modèle `PaysFrancaisEtranger` (nom unique, clé étrangère vers sa
circonscription), consultable et corrigeable dans l'admin sans
déploiement. La migration `circonscriptions.0004` le charge à partir du
tableau n° 1 ter du Code électoral (inchangé depuis 2009), avec les noms de
pays actualisés (Serbie, Monténégro et Kosovo pour « Serbie-et-Monténégro »,
Soudan du Sud avec le Soudan, Eswatini, Macédoine du Nord). Les territoires
absents du tableau (Palestine, Corée du Nord, Bhoutan, Taïwan) n'y figurent
pas : aucun rattachement inventé. Le résultat est le fragment habituel,
dans le même panneau : le député de la circonscription et les 12 sénateurs
des Français établis hors de France, sans élus locaux.

**Alimentation de `PaysFrancaisEtranger`** : uniquement par la migration
`circonscriptions.0004`, exécutée une fois au `migrate` (`update_or_create`,
donc sans doublon) ; aucune tâche Celery ni import. Il n'existe pas de
source lisible par une machine (le tableau n'est publié que dans le Code
électoral : Légifrance derrière Cloudflare, archive LEGI de la DILA de
plusieurs Go pour un tableau inchangé depuis 2009), et il ne change qu'à
un redécoupage voté par le Parlement. Règle de mise à jour :

- **correction ponctuelle** (ajouter un pays, corriger un rattachement) :
  l'admin suffit ;
- **redécoupage** : une nouvelle migration de données, versionnée dans git,
  pour que tous les environnements aient le même contenu. Une modification
  faite seulement dans l'admin de production ne se retrouve que dans les
  bases restaurées depuis sa sauvegarde, jamais dans une base créée de zéro
  (qui repart du contenu des migrations).

**Pacifique : géocodeur et fond de carte** (constaté le 2026-10-04). Le
géocodeur IGN trouve Nouméa et Papeete (rues et communes), mais pas
Wallis-et-Futuna : là-bas, seul le clic sur la carte fonctionne. Le Plan IGN
ne couvre ni la Nouvelle-Calédonie, ni la Polynésie française, ni
Wallis-et-Futuna (tuiles en 404) : `carte-circonscriptions.js` recharge
chaque tuile du Plan en erreur depuis les orthophotos IGN
(`ORTHOIMAGERY.ORTHOPHOTOS`), qui les couvrent. Ce repli ne coûte aucune
requête là où le Plan existe. Les contours ont un liseré blanc pour rester
lisibles sur ces photos. Pas de gestion non plus des redécoupages
électoraux passés : un seul jeu de contours "actuel" (le dernier redécoupage
remonte à 2010/2012, aucun changement depuis).

**Géocodage d'adresse** : `data.geopf.fr/geocodage` (voir
`integrations/geocodage.py`). Successeur direct de l'ancienne API Adresse /
Base Adresse Nationale (`api-adresse.data.gouv.fr`), décommissionnée fin
janvier 2026 et reprise par l'IGN sous la Géoplateforme — même service, même
format de réponse GeoJSON, nouvelle URL.

**Rapprochement `Elu` ↔ `Circonscription`** : par nom de département (+
numéro pour un député) plutôt que par code INSEE — les mandats AN
(`election.lieu.departement`/`numCirco`) ne portent que le nom du
département, jamais son code numérique ; les noms de département français
sont uniques, donc une clé de jointure fiable sans code commun aux deux
sources — à condition que le libellé soit identique des deux côtés, ce qui
n'était pas le cas partout : "Réunion" à l'AN contre "La Réunion" dans les
contours, "Alpes de Haute-Provence" sans tirets au Sénat. Les député·es de
La Réunion et un sénateur des Alpes-de-Haute-Provence n'apparaissaient donc
jamais dans "Trouver mes élus" (constaté le 2026-10-02). Corrigé par une
table d'alias appliquée à l'import (`apps.elus.tasks._ALIAS_DEPARTEMENT`,
`normaliser_departement`) et une migration de données pour les lignes déjà
en base (`elus.0012_normalise_departement_nom`). Tout nouvel écart de
libellé (nouvelle source, renommage) se corrige au même endroit. Même jour,
autre trou : environ 325 ancien·nes élu·es créé·es avant l'ajout de
`departement_nom`/`numero_circonscription`, jamais mis·es à jour depuis (les
imports historiques ne font que `get_or_create`), manquaient dans la liste
des anciens élus d'une circonscription — rattrapé·es à partir de leur
libellé `circonscription` (`elus.0013_departement_anciens_elus`).

Voir `Elu.departement_nom`/`numero_circonscription`, additifs au
`CharField circonscription` existant (libellé d'affichage, inchangé, toujours
exposé tel quel par l'API publique).

**Carte** : **MapLibre GL JS** vendoré (`apps/site/static/site/js/maplibre-gl.mjs`,
son worker `maplibre-gl-worker.mjs` et `css/maplibre-gl.css`, comme
`htmx.min.js`/`pico.classless.min.css` — pas de build npm, voir la section
front-end ci-dessous), rendu WebGL, avec les tuiles
raster IGN Géoplateforme (`data.geopf.fr/wmts`, couche
`GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2`, `TILEMATRIXSET=PM_0_19` — vérifié via son
`GetCapabilities` public, service gratuit sans clé). Contours chargés en
surcouche, géométrie simplifiée côté base (voir
`apps.site.views.carte.ContoursTerritoiresView`).

**Rendu WebGL** : le passage de Leaflet à MapLibre (2026-10-03) apporte le
rendu GPU, qui n'est plus borné par le nombre de nœuds DOM, et des gestes plus
fluides.

**MapLibre 6, chargé en module ES sans build** (2026-11-20, depuis la 4.7.1) :
la version 6 n'est plus publiée qu'en **module ES** (`maplibre-gl.mjs` et son
worker), sans bundle UMD. On avait d'abord conclu qu'il faudrait une étape de
build pour la charger, d'où le gel en 4.7.1 : c'est faux. Les deux fichiers
sont autonomes (aucun `import`), et un `<script type="module">` les charge tels
quels. CLAUDE.md interdit un pipeline de build (npm, bundler), pas les modules
ES natifs. Le chargement est centralisé dans `site/_maplibre.html` :

- le module expose l'espace de noms sous `window.maplibregl`, le nom global de
  l'ancien bundle : `carte-circonscriptions.js` reste un script classique, et
  son repli « carte indisponible » couvre aussi les navigateurs sans modules ES ;
- `setWorkerUrl` reçoit l'URL `{% static %}` du worker : le stockage à
  manifeste de la production hache les noms de fichiers, et la détection
  automatique du worker (relative à `import.meta.url`) viserait le nom non
  haché. Le worker étant servi depuis notre domaine, la CSP n'aurait pas besoin
  de `worker-src blob:` ;
- WhiteNoise sert les `.mjs` en `text/javascript`, type qu'un navigateur exige
  pour exécuter un module.

**WebGL2** est obligatoire depuis la version 6 : sans lui, le constructeur de
`Map` lève `GPUInitializationError`, intercepté pour afficher le même repli
(la recherche d'adresse reste utilisable).

### Carte des territoires : cinq échelons, choisis par le visiteur

Reconstruit le 2026-10-03. Trois choix structurants, tous visibles sur la page :

**Le niveau affiché est choisi par le visiteur, jamais par le zoom.** Un
`<select>` propose région, département, EPCI, commune, circonscription ; le
défaut est la **région** (seul échelon lisible d'un seul coup d'œil depuis la
vue initiale). Avant, le niveau était décidé tacitement par le zoom
(`ZOOM_MIN_CONTOURS` dans le JS) : au zoom initial, **aucun** territoire
n'était affiché, la carte se réduisait à un fond de tuiles. Le zoom ne sert
plus qu'à cadrer, il ne choisit plus à la place du visiteur.

**Une seule source pour les quatre échelons administratifs**, et non une
dérivation : `apps.territoires` (modèles `Region`/`Departement`/`Epci`/
`Commune`) est alimenté par la publication Etalab des contours administratifs
(`etalab-datasets.geo.data.gouv.fr`, d'après ADMIN EXPRESS de l'IGN, voir
`integrations/contours_administratifs.py`). Deux options avaient été
envisagées avant cette recherche :

- *Dériver les départements par union des circonscriptions* (choix initial,
  avant de connaître la source Etalab) : refusé après mesure — l'union brute
  **échoue** sur les données réelles (`TopologyException: side location
  conflict`, géométries invalides) et exigerait `ST_MakeValid` partout, pour
  un découpage différent des trois autres échelons alors que tous sont
  disponibles d'une seule source ;
- *Contours commune par commune via `geo.api.gouv.fr`* : inutilisable, l'API ne
  renvoie une géométrie que pour **une** entité à la fois (36 912 requêtes pour
  les communes) ;
- *ADMIN EXPRESS* est aussi ce qui sert de référence à `geo.api.gouv.fr`
  lui-même — d'où un découpage cohérent avec le reste du web public.

Les **circonscriptions** restent une source séparée (`apps.circonscriptions`,
Ministère de l'Intérieur) et un échelon à part entière dans le sélecteur : les
deux jeux de limites ne coïncident pas et ne sont jamais mélangés.

**Le poids des contours est piloté par l'étendue de la vue, pas par le zoom** :
la simplification vaut `max(plancher de l'échelon, étendue/300)` degrés
(`_tolerance_simplification`). Sans cette règle, l'endpoint renvoyait 5,8 Mo
pour les circonscriptions et 10 Mo pour les communes sur la France entière,
et la carte était inutilisable à l'échelle nationale. Et quand l'échelon
choisi est trop fin pour la vue — communes au-delà de 2° de large, EPCI au-delà
de 6° — l'endpoint ne renvoie **rien** et un message (« Zoomez pour afficher
 les communes ») : les deux seuls seuils mesurés sur la France entière, qui
donnent 18 Ko (régions), 57 Ko (départements), 224 Ko (circonscriptions) et
 71 Ko (communes à l'échelle d'une ville).

L'import est une **tâthode manuelle** (comme celui des circonscriptions) :
ces contours ne changent qu'à la publication annuelle d'un millésime, dont la
référence est épinglée dans le connecteur (`MILLESIME`).

### Carte : couleur politique et fiche de territoire

Ajouté le 2026-10-03, en réponse à une demande de carte « plus punchy » et
interactive.

**La couleur d'un territoire est celle du parti majoritaire parmi ses
parlementaires** (députés, et sénateurs aux échelons département et région) —
les mêmes couleurs que les barres de l'hémicycle de l'accueil, prises dans
`Parti.couleur` : une seule palette pour tout le site, jamais inventée côté
front. Le calcul n'est **pas** fait à la volée : il est précalculé dans des
colonnes dénormalisées (`parti_code`, `parti_couleur`, `parti_sieges`,
`sieges_total`) par `apps.territoires.tasks.recalculer_cartes_politiques`, et
l'endpoint de contours se contente de les lire. Voir la section suivante pour
ce que cela a changé.

Deux limites assumées, les deux tenant aux données :

- **Les élus locaux n'ont pas de parti.** Le RNE n'en publie aucun (voir
  `EluTerritorial.__doc__`). Aux échelons commune et EPCI, la couleur est donc
  celle du **député qui représente la commune**, pas celle de son maire ; un
  territoire sans parlementaire attribué garde une teinte neutre. On ne
  colore pas un EPCI avec le parti de son département sans le dire, et on ne
  fabrique pas de couleur locale.
- **Départements et régions sont reliés aux élus par leurs communes, jamais
  par libellé** : les noms de département ne concordent pas entre les deux
  sources (« Alsace » côté Etalab, « Bas-Rhin » côté AN), et les **codes** non
  plus outre-mer (Etalab numérote comme l'INSEE, « 971 », « 988 » ;
  `Circonscription` comme l'AN, « ZA », « ZN »). Un département a les
  circonscriptions de ses communes (`Commune.circonscription_codes`), dont
  les libellés viennent de `Circonscription`, seule source réconciliée avec
  `Elu` par la table d'alias de l'import (voir
  `Departement.objects.noms_parlementaires`). Avant ce rattachement (correctif
  du 2026-10-04), une jointure par code ne trouvait aucun élu ultramarin :
  fiches sans sénateurs, outre-mer sans couleur. Saint-Barthélemy et
  Saint-Martin ont chacun le sénateur de leur île (`TerritoireSenatorial`).
- **Les sénateurs « sans groupe » (`AUCUN`) ne sont pas un parti dominant** :
  juste après un renouvellement sénatorial, tous le sont le temps que les
  groupes se forment, et la carte des régions virait au gris. Ils comptent dans
  le total des sièges, jamais comme couleur.

**Commune et EPCI : le rattachement aux circonscriptions est précalculé**
dans `Commune.circonscription_codes`, à l'import des contours
(`apps.territoires.tasks.rattacher_communes_aux_circonscriptions`). Il vient
de la **liste officielle des bureaux de vote par circonscription** (data.gouv.fr,
extraite des résultats du ministère de l'Intérieur, même producteur que les
contours de circonscriptions) : une commune a les circonscriptions de ses
bureaux. C'est la seule source exacte des 124 communes réparties sur plusieurs
circonscriptions (Paris sur 18, Marseille sur 7, Lyon sur 4, Strasbourg sur
3) : une commune a donc **une liste** de circonscriptions, et sa fiche tous
ses députés. La géométrie ne pouvait pas le donner : le containment exact ne
trouve rien (contours communaux simplifiés à ~1 km par Etalab, contre des
circonscriptions au mètre), le recoupement (`ST_Intersects`) attribue deux
circonscriptions à 43 % des communes (15 216 sur 34 912), et le seul
centroïde n'en donnait qu'une à Lyon. Le centroïde reste le **repli** des
communes absentes de la liste (communes nouvelles créées depuis, une
soixantaine) ; les Terres australes et Clipperton, inhabitées, n'ont pas de
circonscription.

Les **arrondissements de Paris, Lyon et Marseille**, eux aussi affichés sur
la carte, ne figurent pas dans la liste, qui ne connaît que la commune.
Jusqu'au 2026-10-06 ils passaient par le centroïde : une seule
circonscription chacun, et celui de Paris 12e, tiré vers l'est par le bois
de Vincennes, tombait dans le Val-de-Marne — Paris comptait alors un député
et six sénateurs de trop. Ils reçoivent désormais les circonscriptions de
leurs bureaux : le numéro de bureau commence par celui de l'arrondissement
(« 1205 » : 12e arrondissement, voir
`apps.territoires.tasks.BASE_ARRONDISSEMENTS`).

**Le clic sur un territoire ouvre sa fiche** (`TerritoireElusView`, rendu
serveur échangé par htmx, donc liens vers les fiches d'élus cliquables) :
députés et sénateurs de l'échelon, et le conseil territorial concerné — le
conseil municipal pour une commune, le conseil communautaire pour un EPCI, le
conseil départemental pour un département, le conseil régional pour une région.
Les listes longues sont repliées en `<details>` : un conseil régional compte
~200 élus, la fiche doit rester lisible d'un coup d'œil, sans tronquer.

Ce clic **remplace** l'ancien « clic = qui me représente à ce point », qui
aurait été contradictoire (toute la carte est couverte de territoires, il n'y a
plus de « vide » où cliquer). La question d'origine est conservée par trois
entrées, qui pointent toutes vers le même `RechercheParPointView` : le bouton
« Qui me représente ici ? » de la fiche (avec les coordonnées du clic, pas le
centre du territoire), la recherche par adresse, et la touche `Entrée` sur la
carte.

**Pas de popup** : la fiche s'affiche dans un bloc de la page, sous la carte
(`#fiche-territoire`), et non dans une bulle ancrée au point cliqué. Une popup
au-dessus de la carte recouvrait la carte, se faisait rogner selon la largeur
de l'écran, et coupait les listes longues. Un bloc du flux a en plus le
même emplacement pour les quatre entrées (clic, recherche, géolocalisation,
touche `Entrée`) : une seule forme de lecture à comprendre. C'est une
`region` nommée et non un `dialog` — ce n'est pas une fenêtre modale, le
visiteur continue à lire et à défiler — et elle se ferme par son bouton `✕`.

Le clavier, lui, est écouté sur le **canvas** de MapLibre — c'est lui qui reçoit
le focus, le conteneur `#carte` n'étant qu'un `div` non focusable (vérifié :
pas de `tabindex`).

### Carte : performances, mesurées avant/après

Le point de départ mesuré (Leaflet, couleurs calculées à la volée) : le rendu
tenait 62 fps et la charge ne pesait que 24-39 Ko — **le client n'était pas le
goulot**. Les deux points lents étaient côté serveur :

| Échelon (France entière) | Avant | Après |
|---|---|---|
| régions | 0,10 s / 18 Ko | **0,03 s** / 18 Ko |
| départements | 0,14 s / 54 Ko | **0,03 s** / 53 Ko |
| circonscriptions | 1,69 s / 295 Ko | **0,09 s** / 220 Ko |
| EPCI (vue de 3°) | 0,79 s | **0,04 s** |

Trois décisions expliquent l'ensemble :

1. **La couleur politique est précalculée** (`recalculer_cartes_politiques`,
   planifiée chaque jour à 06:45 juste après le dernier import d'élus et de
   partis — elle était manuelle jusqu'au 2026-10-04, et un changement de
   groupe laissait la carte périmée) et l'endpoint ne fait plus qu'une lecture. C'est ce qui supprime la jointure spatiale par
   circonscription visible, responsable des 1,69 s et des 0,79 s.
2. **La simplification se fait en base, et dans le bon ordre** : la tolérance
   est en degrés, donc `ST_Simplify` s'applique *avant* toute reprojection.
   L'appliquer après un passage en 3857 revient à simplifier de 5 cm — mesuré :
   20 Mo au lieu de 247 Ko sur les 539 circonscriptions.
3. **Les couches et leurs couleurs sont déclarées dans le style MapLibre**
   (`fill-color` lu sur `parti_couleur`), et non ajoutées à la main après le
   chargement : les couches ajoutées à la main n'étaient pas retenues de façon
   fiable (la source disparaissait du style sans lever d'erreur).

**Ce qui n'a pas pu être fait : les tuiles vectorielles (MVT).** C'était le
plan initial — une tuile de quelques kilo-octets, mise en cache, au lieu de la
vue entière. Il est bloqué des deux côtés dans les versions déployées :

- `ST_AsMVT` côté PostGIS 3.6 n'expose ici que la forme à cinq arguments
  (`ST_AsMVT(row, geom, extent, nom, valeur)`) et son dernier argument est
  interprété comme un *nom de colonne* : tout appel avec une propriété échoue
  (`Could not find column …`). Les fonctions sont installées dans le schéma
  `public` plutôt que `postgis`, ce qui annonce une restauration partielle ;
- MapLibre **refuse les sources GeoJSON tuilées** (`sources.t: unknown
  property "tiles"`), ce qui empêche de contourner le problème côté client.
  C'est la spécification de style qui ne prévoit pas de `tiles` pour une source
  `geojson`, pas une limite de version : constaté en 4.7.1, toujours vrai en
  6.14.0 (vérifié dans le schéma embarqué).

L'endpoint de contours rend donc un GeoJSON de la fenêtre visible, mais à la
simplification près : ce qu'il perd en tuilage, il l'a regagné sur le
précalcul. Un point de vigilance pour la suite : `ST_AsMVTGeom` — qui sert à
découper les géométries à l'emprise d'une tuile — **fonctionne**, donc seule
la construction du conteneur MVT manque : la bascule vers la forme complète de
`ST_AsMVT` suffirait.

### Carte : filtres et boutons posés sur la carte

- **Puces de niveau**, seul contrôle de l'échelon affiché : elles **remplacent**
  le `<select>` de la barre d'outils, supprimé parce qu'il faisait doublon, et
  sont donc affichées sur **tous** les écrans, téléphone compris (elles y
  étaient masquées tant que ce `<select>` existait). Un `radiogroup` (et non
  cinq boutons indépendants) pour qu'un lecteur d'écran annonce « 3 sur 5 » et
  que les flèches suffisent. Deux libellés par échelon : le texte affiché est
  court (« EPCI ») pour tenir sur une ou deux lignes, `data-libelle` porte le
  libellé complet (« EPCI (intercommunalités) »), c'est lui qui est annoncé au
  lecteur d'écran quand l'échelon change — sans lui, l'annonce disait « EPCI »
  là où l'écran disait « Communes ».
- **Légende = filtre par parti** : une ligne par parti présent dans la vue,
  avec ses sièges et le nombre de territoires dont il est majoritaire
  (« en tête : N »). Les sièges sont **tous** ceux du parti dans la zone
  visible, comptés sur l'échelon qui les partitionne : régions ou
  départements (députés et sénateurs, `sieges_par_parti`), sinon
  circonscriptions (un député chacune). Députés et sénateurs sont affichés
  séparément (« 62 députés + 29 sénateurs ») : additionnés, un parti changeait
  de total d'un échelon à l'autre, les sénateurs n'étant rattachables qu'aux
  départements et régions. Jusqu'au 2026-10-06 la légende
  sommait `parti_sieges` sur les territoires où le parti est en tête : ses
  élus disparaissaient partout où il est deuxième, et chaque député était
  recompté dans chaque commune de sa circonscription (« RN 10 937 sièges » au
  niveau communes, pour 118 députés). Un parti en tête nulle part reste listé,
  bouton désactivé : le filtrer viderait la carte. Cliquer
  une ligne n'affiche plus que ces territoires, cliquer à nouveau annule, « Tout
  afficher » remet à zéro. Pas de contrôle séparé à maintenir en plus : la
  légende *est* le filtre. Les territoires sans parti connu restent visibles
  dans tous les cas, sinon le filtre laisserait des trous inexpliqués.

  Elle est **repliable** (`aria-expanded` + `aria-controls`), repliée d'emblée
  sous 700 px : ouverte, elle masquait près de la moitié de la carte, qui est le
  seul endroit où l'on voit ce qu'on filtre. Pliée, elle tient sur une ligne et
  son intitulé annonce quand même le nombre de partis en jeu.

### Carte : accessibilité et utilité (2026-10-03)

Changements tous vérifiés dans un navigateur réel, listés parce qu'ils
répondent à des défauts constatés, pas à des principes :

- **La carte est une région nommée** (`role="region"` + `aria-label`) : elle
  était annoncée « groupe » sans nom. Le `aria-describedby` qui pointait vers
  le mode d'emploi a été retiré avec ce mode d'emploi (voir plus bas).
- **Le clavier peut résoudre un point** : `Entrée` et `Espace` sur la carte
  résolvent le point au centre de la vue, ce que le clic fait ailleurs sur la
  carte. Une bibliothèque de carte sait déplacer et zoomer, pas sélectionner :
  sans ce traitement la fonction de la page entière était inaccessible sans
  souris.
- **Tout changement est annoncé** dans une région `role="status"`
  (`#carte-statut`) : échelon affiché, contours en erreur, lieu résolu. L'échelon
  n'est annoncé qu'au changement, pas à chaque déplacement — il écrasait le
  message du geste en cours (géolocalisation, ouverture d'une fiche), que le
  visiteur n'entendait jamais.
- **La fiche de résultat est un bloc de la page** (`role="region"`,
  `tabindex="-1"`) qui reçoit le focus à l'ouverture — sans cela, un visiteur au
  clavier, ou sur téléphone où le résultat s'ouvre hors de l'écran, ne voit
  rien se passer. Le défilement est `block: "nearest"` : avec la carte en
  pleine hauteur, un `block: "start"` sautait à chaque résultat alors que la
  fiche était déjà sous les yeux.
- **Le repli sans JavaScript fonctionne** : le formulaire de recherche est un
  `GET` classique vers la page de recherche (il n'était qu'htmx, donc la page
  était entièrement morte sans JS), et les suggestions sont de **vrais liens**
  `?lat=…&lon=…` que le navigateur suit, la vue rendant le résultat côté
  serveur via `contexte_resolution_point` — le même code de résolution que
  l'endpoint htmx. La carte elle-même reste hors de portée du repli (MapLibre) :
  un `<noscript>` le dit et renvoie vers le formulaire.
- **La molette ne bloque plus le défilement de la page** : le zoom à la molette
  est désactivé par défaut (il l'était pas, et la page ne défilait plus quand le
  pointeur était sur la carte) et réactivable par une case à cocher.
- **Courses de requêtes supprimées** : les contours sont chargés avec un
  `AbortController` — deux réponses arrivant dans le désordre affichaient les
  contours d'une zone que le visiteur ne regarde plus — et les échecs réseau
  sont rattrapés et annoncés (le `fetch` n'avait pas de `.catch()` : promesse
  rejetée non gérée, contours absents sans explication).
- **Survol et infobulle** nomment le territoire sous le curseur (le `libelle`
  est calculé côté serveur), et la vue est partageable : `?lat=&lon=&zoom=
  &niveau=` est mis à jour à chaque déplacement (`replaceState`, pas
  `pushState`) et restauré au chargement.
- **Thème sombre** : les tuiles raster de l'IGN n'existent qu'en version
  claire, et MapLibre rendant fond **et** contours dans un unique canvas,
  inverser le canvas inverserait aussi les couleurs politiques. Une carte claire
  vaut mieux que des couleurs de parti fausses (voir la limite « MapLibre »
  plus haut).
- **La recherche se parcourt au clavier** (`site/js/recherche-territoire.js`) :
  le champ est un `role="combobox"` dont l'`aria-expanded` suit la présence de
  suggestions, `flèche bas` entre dans la liste, les flèches la parcourent,
  `Échap` rend la main à la saisie **sans effacer la saisie**, et l'état de
  la liste est annoncé. Les suggestions restent de vrais liens : le fichier
  n'ajoute que ce que le HTML ne sait pas faire, jamais ce qu'il sait déjà.
- **Contrôles retirés de la carte, sur demande explicite** : « Vue France »,
  « Copier le lien », la case « Zoom à la molette », puis le `<select>`
  d'échelon — les puces le faisant déjà. La carte n'a donc plus **aucun**
  contrôle hors des panneaux posés dessus : les puces pour l'échelon, la
  légende pour le filtre par parti. La vue reste partageable par l'URL
  (`?lat=&lon=&zoom=&niveau=` est toujours écrit à chaque déplacement, voir plus
  haut) : c'est la copie dans le presse-papiers qui disparaît, pas la
  fonctionnalité. Le zoom à la molette reste désactivé par défaut, mais sans
  moyen de le réactiver — au-dessus d'une carte il empêchait de faire défiler
  la page, et le geste tactile fait le même office.
- **Les textes d'aide affichés ont été supprimés** (sous le champ de
  recherche et sous la carte, avec le bouton « Aide » qui les repliait) : ils
  prenaient de la hauteur sans rien apprendre. Conséquence assumée :
  `aria-describedby` disparaît du champ et de la carte, qui n'ont plus que
  leurs noms accessibles ; les comportements clavier (`Entrée`/`Espace` sur la
  carte, flèches dans les suggestions) restent en place, décrits ici plutôt
  qu'à l'écran. Le `<noscript>` annonçant la carte comme non affichable est
  conservé : sans JavaScript, la page doit dire où aller.

### Bug réel corrigé : icône du marqueur Leaflet en 404 depuis le passage en `DEBUG=False`

Repéré dans les logs de production (2026-09-07, en marge d'un autre
échange) : `GET /circonscriptions/marker-icon-2x.png` et
`marker-shadow.png` en 404 à chaque clic sur la carte, avec l'URL
relative à la page courante plutôt qu'au dossier des statiques.

**Cause** : Leaflet 1.1.1 (vendoré) devine le dossier de ses icônes par
défaut (`L.Icon.Default._detectIconPath()`) en cherchant un nom de fichier
se terminant littéralement par `"marker-icon.png"` dans le
`background-image` calculé d'un élément `.leaflet-default-icon-path`
(défini dans `leaflet.css`), avec repli sur un `<link href="...leaflet.css">`
si cette première méthode échoue. Les deux reposent sur une correspondance
de **nom de fichier littéral** — cassée dès que WhiteNoise
(`CompressedManifestStaticFilesStorage`, actif depuis le passage en
`DEBUG=False`, voir plus bas "Séparation des rôles...") renomme les
fichiers statiques avec un hash (`marker-icon.2273e3d8ad92.png`,
`leaflet.f18ae622e307.css`) : ni l'un ni l'autre motif ne matche plus, la
détection renvoie une chaîne vide, et Leaflet résout ses icônes par
rapport à l'URL de la page plutôt qu'au dossier des statiques. Un défaut
qui ne pouvait pas se voir avant le passage en production (`DEBUG=True`
sert les fichiers sans hash).

**Corrigé en renseignant explicitement `L.Icon.Default` au chargement**
(`L.Icon.Default.mergeOptions({iconUrl, iconRetinaUrl, shadowUrl})`,
`carte-circonscriptions.js`) plutôt qu'en laissant Leaflet deviner : les 3
URLs sont résolues côté serveur via `{% static %}` (donc correctement
hachées) et transmises en attributs `data-url-marker-*` sur `#carte`
(`_recherche_circonscription_carte.html`) — même mécanisme déjà en place
pour `data-url-resolution-point`/`data-url-contours`.

### Extension aux élus territoriaux (2026-09-07)

Besoin citoyen élargi : voir aussi le maire, les conseillers municipaux/EPCI/
départementaux/régionaux qui représentent le point résolu, pas seulement
député/sénateurs — la page (désormais titrée "Trouver mes élus" côté front,
URLs/routes `recherche-circonscription*` inchangées pour ne pas casser un
lien indexé) réutilise le même point déjà résolu par
`RechercheParPointView` plutôt que d'introduire un second mécanisme de
recherche parallèle.

**Nouveau référentiel `apps.elus_territoriaux.CommuneReferentiel`**
(`commune_code` unique → `departement_code`/`region_code`/`canton_code`),
alimenté par un nouveau connecteur `integrations/cog_insee.py` (Code
Officiel Géographique, INSEE — fichier "communes"). Nécessaire car le RNE ne
fournit que le sens inverse (un conseiller départemental connaît son canton,
mais rien ne donne le canton d'une commune quelconque) : ce référentiel sert
de pivot pour résoudre conseiller départemental (par canton) et régional
(par région) à partir d'une commune. Upsert en masse (`bulk_create
(update_conflicts=True)`, ~36 900 communes, au-dessus du seuil CLAUDE.md
imposant un upsert par lots), tâche mensuelle
`importer_communes_referentiel_depuis_source`.

**Rapprochement par code, pas par nom** : contrairement à
`Elu.departement_nom` (AN/Sénat, ci-dessus), `CommuneReferentiel.region_code`
et `.canton_code` sont comparés directement aux codes déjà stockés sur
`EluTerritorial` (`region_code`, `canton_code`) — vérifié empiriquement que
les deux sources (COG et RNE) utilisent exactement le même format
(`canton_code` : `<departement_code><numéro>`, ex: "0101" pour
Ambérieu-en-Bugey/Ain ; `region_code` : code INSEE à 2 chiffres, ex: "84"
pour Auvergne-Rhône-Alpes) sur une même commune réelle prise dans les deux
fichiers indépendamment, avant d'écrire le moindre code de rapprochement.
Plus robuste qu'un rapprochement par nom (aucun risque d'écart
d'accentuation/orthographe entre les deux sources).

**Le COG n'a pas de permalien stable dans le temps**, contrairement au RNE
(voir ci-dessus) : chaque millésime annuel est une ressource data.gouv.fr
distincte, avec une URL insee.fr datée par année
(`v_commune_2026.csv`) — `integrations.cog_insee.URL_COMMUNES` nécessitera
une mise à jour manuelle à chaque nouveau millésime, même limitation que
`integrations.senat.DEBUT_TRIENNAT_COURANT`.

**Géocodage inverse** (`integrations.geocodage.commune_depuis_point()`,
endpoint `/geocodage/reverse` de la même Géoplateforme IGN) : résout le
`citycode` d'un clic carte, qui n'a pas de coordonnée déjà connue
contrairement à une adresse sélectionnée dans les suggestions (celles-ci
transmettent leur `citycode` directement — déjà présent dans la réponse de
`rechercher_adresse()` mais jusqu'ici jamais propagé au clic — évitant un
aller-retour réseau superflu). Un échec réseau du géocodage inverse
n'interrompt jamais l'affichage : la section "Élus locaux" est simplement
omise, le reste (circonscription, député, sénateurs) continue de fonctionner
normalement.

**Repli sur l'index "poi"/catégorie "commune" (2026-09-09)** : l'index
"address" utilisé en premier (`integrations.geocodage.inverser()`) n'a pas de
point à proximité des zones rurales/forestières/de montagne peu construites —
un clic sur la carte à faible zoom (précision au pixel plus grossière)
atterrit fréquemment dans une de ces zones, faisant échouer toute la section
"Élus locaux" alors qu'une commune existe bien à cet endroit (signalé par un
utilisateur). `commune_depuis_point()` se rabat alors sur l'index
"poi"/catégorie "commune" (un point par commune, ~35 000 au total, couvre
tout le territoire) quand la recherche d'adresse ne renvoie rien.
Imprécision acceptée : le POI "commune" le plus proche n'est pas
géométriquement garanti d'être celui qui contient réellement le point
(pas de vraie recherche point-in-polygone sur les limites communales dans ce
projet) — un clic pile sur une frontière communale peut donc résoudre la
commune voisine. Jugé très inférieur à l'absence totale de résultat que ce
repli corrige.

**`EluTerritorial` n'a ni date de fin de mandat ni parti** (limitations RNE
déjà documentées ci-dessus) : contrairement à AN/Sénat, aucun split
actuels/anciens ni badge parti dans les 4 nouvelles listes affichées — nom et
`fonction` (texte source, jamais réécrit) uniquement.

**Ordre d'affichage : tête de collectivité puis rangs, sur demande explicite
de l'utilisateur** (`apps.site.views.commun._rang_fonction`) — le maire (ou
président du conseil communautaire/départemental/régional) en premier, puis
les adjoints/vice-présidents dans l'ordre de leur rang numérique ("1er
adjoint au Maire" avant "2ème adjoint au Maire", "4ème Vice-président" avant
"10ème..."), puis les membres simples (fonction vide) par ordre alphabétique.
Dérogation ciblée à la règle générale "ne jamais reparser le texte libre
`fonction`" (voir le commentaire du modèle `EluTerritorial.fonction`) :
un simple `^\d+` extrait le rang en tête de chaîne pour trier, sans jamais
modifier le texte affiché lui-même. Tri fait en Python (pas en SQL) sur des
listes courtes (jusqu'à ~200 pour un conseil régional entier) : sans enjeu
de performance, et le format du texte source ne se prête pas à un
`order_by` SQL direct.

### Bug réel corrigé : le président d'un EPCI disparaissait si son domicile n'était pas la commune consultée

Signalé par l'utilisateur (2026-09-07) : recherche sur Betton
(Ille-et-Vilaine, membre de Rennes Métropole) affichant seulement 2 noms pour
"Intercommunalité", sans la présidente (Nathalie Appéré) — vérifié réel
contre la source officielle (metropole.rennes.fr : présidente + 19
vice-présidents, 111 élus). Cause : `conseillers_epci` filtrait
`EluTerritorial` par `commune_code` (celui du point résolu), qui ne renvoie
que les délégués envoyés par CETTE commune au conseil communautaire — un
conseil communautaire d'EPCI est composé de délégués de chacune de ses
communes membres, le président/les vice-présidents pouvant très bien être
domiciliés dans une autre commune membre que celle consultée (Nathalie
Appéré est rattachée à Rennes, pas à Betton). Le même défaut existait pour
toute commune d'un EPCI dont elle n'accueille pas l'exécutif (vérifié aussi
sur Ambérieu-en-Bugey/Cc de la Plaine de l'Ain : le président réel,
Jean-Louis Guyader, n'apparaissait pas non plus).

**Corrigé en affichant tout le conseil communautaire de l'EPCI**, comme pour
le conseil régional (élu sur liste unique couvrant tout le territoire) :
`RechercheParPointView` identifie d'abord l'EPCI du point résolu via une
ligne `commune_code` de `EluTerritorial` (`epci_siren`), puis récupère tous
les membres partageant ce `epci_siren`, plutôt que de filtrer par
`commune_code`. Section "Intercommunalité" repliée dans un `<details>`
(comme conseil municipal/régional) : une centaine de membres pour une grande
métropole (121 pour Rennes Métropole, 88 pour Cc de la Plaine de l'Ain),
trop pour un affichage direct.

**Écart résiduel non corrigé, assumé** : 121 lignes RNE pour Rennes
Métropole contre 111 élus officiels (metropole.rennes.fr) — aucun doublon
constaté (121 `identifiant_source` distincts), écart plausiblement lié au
renouvellement du conseil métropolitain (installé le 9 avril 2026, très
récent) pas encore totalement stabilisé côté RNE. Même famille de limitation
que l'absence de date de fin de mandat déjà documentée ci-dessus (staleness
possible, jamais de suppression) — pas une erreur de la fonction de mapping.

### Département : même correction, plus une pastille "Ma commune"/"Mon canton" plutôt qu'un filtrage

Même défaut identifié par l'utilisateur pour "Département" : filtrer
`conseillers_departementaux` par `canton_code` du point résolu n'affichait
que les 2 élus (binôme paritaire) du canton du citoyen, jamais le reste du
conseil départemental. Contrairement à l'EPCI, un simple "afficher tout le
conseil" aurait ici perdu une information utile : contrairement au président
d'un EPCI (un cas particulier), le lien "ce binôme a été voté par MON
canton" reste pertinent pour n'importe quel conseiller départemental —
d'où le choix, discuté avec l'utilisateur, d'afficher tout le conseil
départemental **et** de marquer les élus du canton du citoyen avec une
pastille, plutôt que de perdre cette information en listant tout sans
distinction.

**Pastille "Ma commune"/"Mon canton"** (`_badge_territorial.html`, classe
CSS `.badge-mandat-ancien` réutilisée telle quelle — même intention
"pastille grise neutre" que pour "Ancien mandat", pas de nouvelle couleur
à inventer) appliquée aux deux échelons composés de délégués/élus envoyés
par plusieurs communes/cantons membres (EPCI, département) : compare
`elu.commune_code`/`elu.canton_code` (déjà affichés) au `commune_code`/
`mon_canton_code` du point résolu (transmis par `RechercheParPointView`).
**Volontairement absente pour la région** : élue sur une liste unique
couvrant tout le territoire régional (pas de découpage électoral par
département/canton, les "sections départementales" du modèle ne servent
qu'à répartir les sièges en interne) — il n'existe pas de sous-groupe "voté
spécifiquement par mon secteur" à distinguer, une pastille y suggérerait à
tort une distinction électorale qui n'existe pas. Pas nécessaire non plus
pour le conseil municipal : la totalité de la liste représente déjà
uniquement la commune du citoyen.

## Historique de législatures/sessions antérieures (AN 14e+15e+16e, Sénat 2006 à 2022)

Périmètre étendu **une législature/session à la fois** au-delà de celle
couverte par les connecteurs principaux (17e AN, sessions 2023+ Sénat) — la
16e AN et la session 2022 Sénat ont été ajoutées en premier, puis la 15e AN
et la session 2021 Sénat, puis la 14e AN et la session 2020 Sénat, enfin les
sessions Sénat 2006 à 2019 d'un bloc (tâches manuelles dédiées, voir
"Sessions Sénat antérieures à 2020 : tâches manuelles séparées" dans la
section des connecteurs). Pas "tout l'historique d'un coup" : un choix de portée assumé
(étendu de proche en proche à chaque nouvelle demande). Les bornes actuelles
sont en revanche des limites de source : la 13e législature est absente de
l'open data de l'AN, et senat.fr ne publie pas les sessions antérieures à
2006.

Côté AN, `integrations.assemblee_nationale.LEGISLATURES_ANTERIEURES` est une
**liste** (`["14", "15", "16"]`), pas une constante unique : chacune des 5 tâches
historiques (`apps.elus.tasks.importer_elus_legislatures_anterieures`,
`apps.partis.tasks.importer_partis_legislatures_anterieures`,
`apps.scrutins.tasks.importer_scrutins_legislatures_anterieures`/
`importer_roles_legislatifs_legislatures_anterieures`, `apps.votes.tasks.
importer_votes_legislatures_anterieures`) boucle sur cette liste plutôt que
de dupliquer 5 tâches par législature ajoutée — étendre à une législature de
plus (ex: la 14e) ne demandera qu'une entrée dans cette liste (et, le cas
échéant, dans `_SUFFIXE_LEGISLATURE`, voir point 4 ci-dessous), pas de
nouveau code de tâche. `apps.elus`/`apps.partis` ne téléchargent l'archive
"tous acteurs" historique qu'**une seule fois** quel que soit le nombre de
législatures ciblées (elle les couvre toutes indifféremment) ;
`apps.scrutins`/`apps.votes`, eux, téléchargent bien une archive distincte
par législature (pas de mutualisation possible, chaque législature a sa
propre archive scrutins/dossiers législatifs).

**AN (15e et 16e législatures)** : l'archive "acteurs actifs"
(`URL_ACTEURS_MANDATS_ORGANES`, utilisée par le connecteur courant) ne
contient, par construction, que les mandats actifs *aujourd'hui* — vérifié
empiriquement qu'elle est vide de tout acteur une fois interrogée sous le
chemin d'une législature terminée. Utilisable en revanche :
`AMO30_tous_acteurs_tous_mandats_tous_organes_historique.json.zip`
(`URL_ACTEURS_MANDATS_ORGANES_HISTORIQUE`), une archive unique (~13,6 Mo) qui
couvre tous les acteurs et tous leurs mandats depuis la XIe législature
(1997), chaque mandat portant un champ `legislature` explicite — trouvée via
la documentation publique de data.assemblee-nationale.fr, pas dans le même
"dossier" que les archives par législature (le numéro de législature dans
son URL n'a d'ailleurs aucune influence sur son contenu, vérifié
empiriquement : "15", "16" et "17" redirigent vers la même archive).
`integrations.assemblee_nationale.iter_scrutins()`/`iter_dossiers_
legislatifs()` sont devenues paramétrables par législature (défaut :
législature courante, rétro-compatible) — même schéma JSON, seule l'URL
change.

Point de conception : un député réélu d'une législature à l'autre (ex: 15e
puis 16e, ou 16e puis 17e) porte le même `identifiant_source` (le "PA..." de
l'AN) dans chacun de ses mandats, mais `Elu` ne modélise qu'un seul couple
circonscription/dates de mandat par personne (pas d'historique comme
`AppartenancePartis`). Pour ne jamais risquer d'écraser les données à jour
de la législature courante avec celles, obsolètes, d'une législature
antérieure, `apps.elus.tasks.importer_elus_legislatures_anterieures` utilise
`get_or_create` — jamais `update_or_create` : un Elu déjà en base n'est
jamais modifié par cet import (voir sa docstring pour pourquoi l'ordre de
`LEGISLATURES_ANTERIEURES` n'a pas d'incidence pratique ici). Son parcours
d'appartenance politique, lui, continue d'être complété normalement pour
tous les élus (y compris ceux déjà en base) par `apps.partis.tasks.
importer_partis_legislatures_anterieures` : `AppartenancePartis` est additif
par construction (clé naturelle elu+parti+date_debut), aucun risque
symétrique à gérer.

Scrutins, votes et rôles législatifs des législatures antérieures réutilisent
tels quels les fonctions pures existantes (`scrutin_depuis_source`,
`loi_depuis_scrutin`, `votes_depuis_scrutin`, `roles_depuis_dossier`) : elles
lisent déjà la législature directement dans chaque enregistrement de la
source, pas une constante figée — seule l'URL interrogée change (voir point 4
ci-dessous pour la 15e, dont le nom de fichier diffère). Les tâches
historiques dupliquent volontairement la structure des tâches `_depuis_
source` existantes (voir `apps/scrutins/tasks/an.py` et `roles.py`,
`importer_scrutins_legislatures_anterieures`/`importer_roles_legislatifs_
legislatures_anterieures`, `apps/votes/tasks.py`,
`importer_votes_legislatures_anterieures`) plutôt que de factoriser via un
paramètre partagé, cohérent avec le choix déjà fait pour AN vs Sénat (tâches
séparées, pas de source= générique) — seule la boucle sur
`LEGISLATURES_ANTERIEURES` a été factorisée, pas la logique métier
elle-même.

**Exposés sommaires d'amendements, 15e/16e (2026-08-26)** : couverts via
`importer_exposes_sommaires_legislatures_anterieures` (manuelle uniquement),
même logique que la législature courante — vérifié directement dans le
contenu réel des deux archives que leur schéma JSON et leur rangement (un
fichier par dossier puis par texte) sont identiques à celui de la 17e, seule
l'URL change (voir `integrations.assemblee_nationale._url_amendements`, la
15e a un nom de dossier différent de son suffixe de fichier :
`amendements_legis/Amendements_XV.json.zip`, pas
`amendements_legis_XV/...`). Depuis le 2026-10-11, ces deux archives sont
servies tronquées par l'AN (coupées au même octet à chaque essai) : le
rapprochement par séance (voir "`Scrutin.expose_sommaire`" plus haut) n'a
pas pu y être appliqué, et l'ancienne méthode par dossier n'avait rien
trouvé (aucun scrutin-amendement de ces législatures n'a de `Loi`). **La 14e reste volontairement non couverte** :
son archive amendements est un unique fichier JSON (677 Mo décompressé,
contre "quelques dizaines de Mo" pour les autres monofichiers déjà gérés
côté scrutins/dossiers) avec un schéma différent (pas de clé
`identification`, `exposeSommaire` directement sous `corps`) ET un
regroupement par **texte législatif** (`refTexteLegislatif`) plutôt que par
**dossier** — incompatible avec `iter_amendements()` en l'état ;
nécessiterait de croiser avec l'archive "dossiers législatifs" 14e pour
reconstruire le lien texte→dossier, plus probablement un parsing en
streaming (le fichier est trop gros pour `json.load()` sans y regarder de
plus près). Gain attendu plus faible que 15e/16e (14e déjà la législature la
moins couverte côté `Loi`/`RoleLoi`, voir plus haut). Chantier séparé, pas
fait, à reprendre sur décision explicite — voir
`integrations.assemblee_nationale.LEGISLATURES_ANTERIEURES_AMENDEMENTS`.

**Sept éléments réels découverts uniquement en exécutant l'import contre
les vraies données** (pas visibles sur des fixtures de test ; les points 5 à
7 sont spécifiques au round 14e/2020, les points 1 à 4 datent du round
15e/16e) :

1. Un très ancien organe (`PO707869`, "Les Républicains", 14e législature)
   porte un `libelleAbrege` incohérent (répète le nom complet au lieu du
   sigle "LR" utilisé par l'organe plus récent du même parti, `PO800508`) —
   `parti_depuis_organe` en déduisait un sigle inconnu dont le `nom`
   (également unique) entrait en collision avec le Parti déjà upserté sous
   l'autre sigle, faisant échouer toute la tâche. Corrigé : le Parti
   existant portant ce `nom` est réutilisé dans ce cas plutôt que
   d'échouer (voir `apps.partis.tasks.importer_partis_legislatures_
   anterieures`, compteur `partis_reconcilies_par_nom`).
2. 2 scrutins sur ~4100 (`VTANR5L16V2390`, `VTANR5L16V3208`, ratification de
   conventions internationales) ont un titre dépassant les 500 caractères
   de `Scrutin.titre` — l'hypothèse "les titres AN tiennent toujours dans
   cette limite" (vérifiée jusqu'ici sur l'ensemble de la 17e législature)
   ne tenait pas sur la 16e. Corrigé : `scrutin_depuis_source` tronque
   désormais le titre (499 caractères + "…"), comme le fait déjà
   `scrutin_depuis_source_senat` — sans dupliquer le texte complet dans
   `description`, déjà utilisée côté AN pour le texte du demandeur du
   scrutin (contrairement au Sénat, où `description` n'a pas d'autre usage).
3. **Aucun scrutin de la 16e législature (ni, vérifié ensuite, de la 15e) ne
   porte l'annotation `objet.dossierLegislatif`** (champ absent, pas juste
   vide — vérifié sur l'intégralité des scrutins des deux législatures),
   alors que ~31 % des scrutins de la 17e la portent. Cette annotation de la
   source semble n'exister qu'à partir de la 17e législature. Conséquence en
   cascade : 0 `Loi` créée pour la 15e et la 16e (`loi_depuis_scrutin`
   fonctionne pourtant correctement — il n'y a simplement rien à rattacher),
   et donc quasiment aucun `RoleLoi` (4 seulement, via des dossiers partagés
   avec la 17e, sur les 810 au total avant l'ajout de la 15e). **Corrigé
   depuis** (voir "Rattachement scrutin/dossier via `voteRef`" ci-dessous) :
   un lien inverse existe ailleurs dans la même source, sur le vote de
   décision finale de chaque dossier — couverture partielle, pas un
   remplacement complet de l'annotation directe.

### Rattachement scrutin/dossier via `voteRef` (AN 14e-17e)

L'archive "dossiers législatifs" (déjà utilisée pour `RoleLoi`) porte, sur
certains de ses actes de type Décision (adoption solennelle), un champ
`voteRef`/`voteRefs.voteRef` contenant l'identifiant exact du scrutin
correspondant (même format que `Scrutin.identifiant_source`, ex:
`VTANR5L16V907`) — le lien inverse de `objet.dossierLegislatif` (qui va du
scrutin vers son dossier ; celui-ci va du dossier vers son scrutin de
décision). `apps.scrutins.tasks.an.scrutins_lies_a_dossier` l'extrait,
`an_loi_depuis_dossier` upserte la `Loi` correspondante si nécessaire (un
dossier découvert par ce biais peut être totalement absent de la base), et
`importer_rattachements_scrutin_dossier_depuis_source`/`_legislatures_
anterieures` ne rattachent `Scrutin.loi` que lorsqu'il est encore vide —
n'écrasent jamais un rattachement déjà établi par l'annotation directe.

**Couverture partielle par construction** : ce champ n'existe que sur le vote
de décision finale d'un dossier, pas sur les votes d'article/amendement —
mesuré en réel (2026-08-09) : 129 scrutins rattachés sur la 14e (0% → ~9,5%),
259 sur la 15e (0% → ~5,9%), 221 sur la 16e (0% → ~5,4%), et **+172
scrutins supplémentaires même sur la 17e** (déjà couverte à 31% par la
méthode directe) — un vrai complément, pas juste un pis-aller pour les
législatures anciennes. Élus, scrutins et votes des législatures antérieures
restent, eux, complets ; seule la couverture Loi/RoleLoi demeure partielle.
Depuis le 2026-10-11, les scrutins-amendements sont en plus rattachés via
leur séance (voir "`Scrutin.expose_sommaire`" plus haut) : effectif sur la
17e, bloqué pour les 15e/16e tant que leurs archives amendements sont
servies tronquées, impossible pour la 14e (format).
4. **Convention de nommage différente pour les archives de la 15e (et de la
   14e)** : contrairement aux archives 16e/17e (`Scrutins.json.zip`,
   `Dossiers_Legislatifs.json.zip`), celles de la 15e sont suffixées `_XV`
   et celles de la 14e `_XIV` (`Scrutins_XIV.json.zip`, `Dossiers_
   Legislatifs_XIV.json.zip`) — les URLs sans suffixe renvoient 404 pour ces
   deux législatures (vérifié empiriquement). Corrigé dans
   `integrations.assemblee_nationale._url_scrutins`/`_url_dossiers_
   legislatifs` via un petit mapping `_SUFFIXE_LEGISLATURE`, à étendre d'une
   entrée si une législature encore plus ancienne est importée un jour et
   suit la même convention.
5. **Format d'archive entièrement différent pour la 14e (pas seulement le nom
   de fichier)** : contrairement à la 15e (même suffixe `_XV`/`_XIV` mais
   schéma JSON interne identique, voir point 4), les archives scrutins et
   dossiers législatifs de la 14e sont un **unique fichier JSON** regroupant
   tous les éléments (`Scrutins_XIV.json`, `Dossiers_Legislatifs_XIV.json`),
   pas un fichier par scrutin/dossier sous `json/...` comme pour toutes les
   législatures suivantes (15e à 17e) — format abandonné par l'AN à partir de
   la 15e. Le contenu de chaque scrutin/dossier individuel, lui, suit
   exactement le même schéma JSON que les archives récentes (mêmes clés :
   `titre`, `objet`, `syntheseVote`, `ventilationVotes`, `dossierParlementaire`
   imbriqué sous `dossiersLegislatifs.dossier[].dossierParlementaire`...) —
   seul le contenant diffère. Corrigé via `_ARCHIVES_MONOFICHIER = {"14"}` et
   une fonction dédiée (`_telecharger_json_monofichier`, charge le fichier
   unique entièrement en mémoire — quelques dizaines de Mo, sans commune
   mesure avec l'archive amendements ~300 Mo volontairement jamais chargée
   entière ailleurs dans ce module) : `iter_scrutins`/`iter_dossiers_
   legislatifs` branchent dessus pour toute législature de ce jeu plutôt que
   d'utiliser `_telecharger_zip_json` (qui suppose un fichier par élément).
   Aucune collision de `Parti.nom` constatée pour les 10 organes GP/PARPOL
   référencés par la 14e (vérifié empiriquement, contrairement au point 1
   ci-dessus pour la 16e) ; 0 % de couverture `dossierLegislatif` comme pour
   la 15e/16e (même limite de source, voir point 3).
6. **Bug réel, silencieux, passé en production avant d'être détecté** : les
   catégories "pour"/"contre" du décompte nominatif de la 14e sont nommées
   `pour`/`contre` (singulier) dans le JSON, pas `pours`/`contres` (pluriel)
   comme sur toutes les archives 15e et suivantes — seules `abstentions`/
   `nonVotants` sont déjà au pluriel dans les deux formes, par coïncidence.
   `POSITION_PAR_CLE_DECOMPTE` (la table de correspondance clé→position,
   conçue et validée uniquement contre des archives 15e+) utilise les formes
   plurielles : `decompte.get("pours")` renvoyait donc silencieusement `None`
   pour toute la 14e, **sans jamais lever d'exception** — seuls les votes
   "abstention"/"absent" (catégories déjà au pluriel) étaient importés,
   aucun vote "pour"/"contre" (la majorité des votes). Un premier import
   réel en production (1354 scrutins, 1 084 348 lignes upsertées d'après le
   compteur de la tâche) n'a inséré que 8806 `Vote` avant que l'écart soit
   remarqué en comparant au volume attendu — corrigé via un petit alias
   explicite (`_CLE_DECOMPTE_ALIAS = {"pours": "pour", "contres": "contre"}`)
   plutôt que renommer la table existante (qui reste la forme "moderne",
   utilisée par le connecteur courant et les rounds 15e/16e). **Aucune
   donnée fausse insérée** (les 8806 lignes déjà en base restaient exactes,
   simplement un sous-ensemble incomplet) : réimporter après correctif
   suffit à compléter, sans purge nécessaire (upsert additif sur la
   contrainte `(elu, scrutin)`, chaque votant n'apparaît que dans une seule
   catégorie par scrutin). Test de non-régression avec un extrait réel ajouté
   (`apps.votes.tests.VotesDepuisScrutinTests`).
7. **Limite de source réelle, non corrigible côté code, découverte en
   creusant l'écart restant après le point 6** : même corrigée, la 14e
   plafonne à ~110 000 votes nominatifs reconstitués contre ~188 000 votes
   agrégés (`decompteVoix`) sur l'ensemble de la législature — un écart
   d'environ 42 %, à comparer aux ~142-147 votes/scrutin en moyenne sur les
   16e/17e contre ~81 sur la 14e. Cause identifiée en inspectant un cas
   concret (scrutin n°2, groupe `PO656002`, position majoritaire "pour",
   57 votants attendus) : `decompteNominatif.pour` y vaut littéralement
   `null`, pas un objet avec une liste vide. **Quand un groupe politique vote
   intégralement en bloc dans sa position majoritaire, l'archive de la 14e
   ne nomme individuellement QUE les dissidents et les non-votants — pas les
   membres ayant simplement suivi la ligne du groupe**, dont l'identité
   précise n'existe donc nulle part dans cette source pour ce cas (convention
   d'archivage différente des législatures suivantes, où le décompte
   nominatif semble toujours complet). Pas corrigé, pas corrigible : aucune
   inférence n'est faite pour "deviner" qui a voté avec son groupe (cohérent
   avec le principe déjà établi ailleurs dans ce projet — résumés de loi,
   ordre de signature RoleLoi — de ne jamais reconstituer une donnée absente
   de la source). Élus, scrutins et la part réellement nommée des votes de
   la 14e restent, eux, fiables à 100 % (aucune ligne `Vote` inventée) ;
   c'est la **couverture**, pas l'exactitude, qui est incomplète pour cette
   seule législature.

**Sénat (sessions 2020, 2021 et 2022)** : contrairement à l'AN, aucune tâche
dédiée n'était nécessaire — `integrations.senat.SESSIONS` est déjà une liste
que les tâches Beat existantes (scrutins/votes/rôles) parcourent
automatiquement ; y ajouter `"2022"`, puis `"2021"`, puis `"2020"` (vérifié :
333 scrutins pour 2022, 153 pour 2021, 190 pour 2020, même format HTML/JSON
que les sessions déjà couvertes) suffit à ce que l'historique soit importé au
prochain run, planifié ou manuel. Le mécanisme de lazy-import par
matricule (`_importer_senateur_ancien_a_la_volee`, voir plus haut) couvre
nativement les sénateurs de cette session n'étant plus en fonction
aujourd'hui, sans code supplémentaire.

Toutes ces tâches historiques AN (sauf l'ajout de sessions aux `SESSIONS` du
Sénat, qui profite des tâches Beat existantes) sont déclenchées
**manuellement uniquement**, jamais planifiées via Celery Beat : une
législature/session terminée ne change plus jamais, un import ponctuel
suffit (typiquement une fois par législature ajoutée à
`LEGISLATURES_ANTERIEURES`, à rejouer seulement si les données doivent être
reconstruites) — voir `README.md`, section "Législatures/sessions
antérieures (historique)", pour les commandes exactes et l'ordre
d'exécution.

## Distinction élus/partis actuels vs anciens (`Elu.mandat_en_cours`)

Avec plusieurs législatures/sessions historiques importées (voir section
ci-dessus), les listes du front (`/elus/`, fiche parti "Élus membres", liste
`/partis/`) mélangent des élus/partis toujours en fonction et d'autres qui ne
le sont plus depuis longtemps, sans que rien ne les distingue — signalé par
l'utilisateur comme un vrai problème d'usage, pas hypothétique.

**`date_fin_mandat` ne suffit pas** pour cette distinction : ce champ reste
vide aussi bien pour un mandat réellement en cours que pour un ancien
sénateur importé "à la volée" (`_importer_senateur_ancien_a_la_volee`) sans
mandat daté dans la source (fréquent avec l'ancien export `ODSEN_ELUSEN`,
voir section Sénat ci-dessus) — un `date_fin_mandat` vide n'implique donc
pas "actuel". D'où un
champ dédié, `Elu.mandat_en_cours` (`BooleanField`), positionné **explicitement**
par chacune des 4 tâches d'import qui créent/mettent à jour un `Elu`, jamais
déduit d'un autre champ :
- `importer_elus_depuis_source` (AN, législature courante) : `True` pour
  chaque élu de l'archive "acteurs actifs" (qui ne référence par construction
  que des mandats en cours), `False` pour les député·es qui en ont disparu
  (voir "Sortie de mandat" ci-dessous).
- `importer_elus_legislatures_anterieures` (AN, législatures antérieures) :
  toujours `False` — et n'écrase jamais un `Elu` déjà présent (`get_or_create`,
  voir section ci-dessus), donc ne peut pas repasser à `False` un élu
  actuellement en poste par ailleurs réélu.
- `importer_elus_depuis_senat` (Sénat, `Etat == "ACTIF"`) : `True` —
  et *auto-corrige* chaque jour (`update_or_create`) tout sénateur qui
  redeviendrait actif entre-temps, y compris un ancien importé à la volée ;
  `False` pour ceux qui ne sont plus `ACTIF` (voir "Sortie de mandat").
- `_importer_senateur_ancien_a_la_volee` (Sénat, votes historiques) :
  toujours `False` — n'est appelée que pour un matricule absent de `Elu` au
  moment de l'import des votes ; un sénateur réellement actif y serait déjà
  (l'import des élus tourne avant, même planification Beat quotidienne).

**Sortie de mandat** : les trois imports "actuels" (AN, Sénat, UE) finissent
par `_clore_mandats_absents` (`apps/elus/tasks.py`), qui repasse à `False`
tout élu de la chambre encore `True` en base mais absent de ce que la source
vient de lister comme actif. Jusqu'au 2026-09-30, cette étape n'existait pas
(un import ne faisait que passer à `True`) : un élu sorti de la source restait
"en cours" indéfiniment — 351 sénateurs pour 348 sièges et 580 député·es
pour 577 constatés au renouvellement sénatorial de septembre 2026, qui
aurait laissé les ~60 sortant·es non réélu·es sur l'échiquier de l'accueil.
Garde-fou : rien n'est clos si la source ne renvoie aucun élu actif (format
changé, réponse vide), pour ne jamais vider une chambre entière d'un coup.
La migration de rétro-remplissage des ~1624 élus déjà en base au moment de
l'ajout du champ (`apps/elus/migrations/0007_backfill_mandat_en_cours.py`)
réutilise faute de mieux l'heuristique `date_fin_mandat IS NULL` ; les
écarts dans un sens comme dans l'autre s'auto-corrigent désormais au
prochain import quotidien.

**Un `Parti` n'a pas de champ équivalent** : "actuel" y est dérivé à la
volée par `PartiListView` (sous-requête `Exists` sur
`AppartenancePartis.elu.mandat_en_cours`), pas stocké — un sigle de parti
n'a pas de cycle de vie propre géré par un import dédié comme `Elu`, une
requête reste à jour automatiquement sans tâche de synchronisation
supplémentaire à écrire/maintenir.

Front : `/elus/` et la fiche élu affichent une pastille "Ancien mandat"
(`_badge_mandat_ancien.html`, style volontairement en retrait — contour, pas
fond plein — pour ne réutiliser aucune couleur déjà chargée de sens ailleurs
sur le site, voir `custom.css`) ; la fiche parti et `/partis/` scindent
plutôt en deux sections ("actuels" / "anciens", ces derniers repliés dans un
`<details>`) — le volume y est plus disparate par parti/globalement qu'une
simple pastille ne suffirait à rendre lisible.

## Reste à faire

Voir la section "État du projet" du [`README.md`](../README.md) pour l'état à
jour. Au 2026-10-02 : les connecteurs d'import AN, Sénat et Parlement
européen (planifiés via Celery Beat, y compris pour les auteurs/rapporteurs
de lois), les élus territoriaux (RNE, COG, DILA), le front-end et la
recherche par circonscription sont en place, avec l'historique AN depuis la
14e législature et Sénat depuis la session 2006-2007 (voir section
ci-dessus), et les scrutins européens regroupés par procédure avec des
titres lisibles. Ces bornes sont des limites de source (13e législature
absente de l'open data de l'AN, sessions Sénat antérieures à 2006 non
publiées). Restent les exposés sommaires d'amendements des 14e/15e/16e
législatures AN (archives tronquées côté source pour les 15e/16e), l'import des
eurodéputés des autres États membres
(seuls les élus français le sont : décomptes partiels, voir "Lois et titres
des scrutins du Parlement européen") et le groupe politique européen des
élus PE. La
couverture partielle de rattachement `Loi`/`RoleLoi` sur les 14e/15e/16e
législatures AN (voir section "Rattachement Scrutin.loi via voteRef" ci-dessus) est en revanche une
limite jugée close le 2026-08-09 (gain trop faible/fragile par les pistes
alors étudiées), rouverte le 2026-10-11 sur demande explicite : le
rapprochement des scrutins-amendements par séance (voir
"`Scrutin.expose_sommaire`") couvre ces législatures dès que leurs archives
amendements seront de nouveau complètes côté source (15e/16e ; la 14e reste
exclue, format différent).

Parcours des textes (`EtapeLoi`, 2026-09-22) : livré en **premier jet**
côté affichage — les libellés de statut, le fil "Aussi en ce moment" de
l'accueil et le tri de la liste par dernière activité sont fonctionnels mais
leur **design reste à retravailler** (demande de l'utilisateur à la
validation) ; la frise de la fiche loi a été refaite le 2026-12-04. Les lois du Sénat sans dossier AN ont leur
parcours depuis dosleg (voir "Parcours des lois du Sénat sans dossier AN").
Restent deux pistes écartées pour ce premier chantier mais jugées
utiles — l'agenda des réunions de commission (jeu "Réunions" de l'AN, pour un
"cette semaine au Parlement") et les amendements déposés en commission (qui
propose quoi, pas qui vote quoi : extension éditoriale du site à rediscuter).

À noter également, chantier non commencé : des statistiques de suivi d'usage
des utilisateurs (pages/scrutins les plus consultés, etc.) — à concevoir en
tenant compte du choix délibéré d'une API publique sans authentification ni
compte utilisateur, en privilégiant une approche respectueuse de la vie
privée (pas de tracking cross-site), voir README.md, "État du projet".
