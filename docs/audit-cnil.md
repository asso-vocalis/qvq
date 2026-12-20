# Audit CNIL / RGPD du site

Revue de conformité du site public (pages, carte, API, doc d'API) et de la
pile qui le sert, au regard du RGPD, de l'article 82 de la loi Informatique
et Libertés (cookies et traceurs, lignes directrices de la CNIL) et de la
LCEN (mentions légales). Elle décrit l'état du code ; à reprendre à chaque
ajout d'un service tiers, d'un traceur, d'un formulaire ou d'un journal.

La page publique qui en découle est `/mentions-legales/`
(`apps/site/templates/site/mentions_legales.html`) : toute évolution d'un
traitement ci-dessous doit y être répercutée.

## Synthèse

| # | Point | Constat | Statut |
|---|-------|---------|--------|
| 1 | Mentions légales (LCEN art. 6 III) | Aucune page | **Corrigé** : `/mentions-legales/`, identité lue dans `.env` (`MENTIONS_*`) — **valeurs à renseigner** |
| 2 | Information des personnes (RGPD art. 13 et 14) | Aucune politique de confidentialité, ni pour les visiteurs ni pour les élus | **Corrigé** : section « Données personnelles » |
| 3 | Doc d'API : scripts sur jsDelivr, Google Fonts | IP des visiteurs de `/api/docs/` et `/api/redoc/` transmise à des tiers hors UE, sans consentement | **Corrigé** : `drf-spectacular-sidecar`, gabarit Redoc sans Google Fonts |
| 4 | Journaux d'accès gunicorn | Chaîne de requête et Referer journalisés : adresse tapée, position GPS | **Corrigé** : format réduit (chemin sans paramètres) |
| 5 | Cookies | Aucun sur le site public ; session/CSRF sur `/admin/` seulement | Conforme (exemptés) |
| 6 | Stockage local `qvq-theme` | Préférence d'affichage choisie par le visiteur | Conforme (exempté), mentionné |
| 7 | Fond de carte IGN | Tuiles chargées par le navigateur sur `data.geopf.fr` : IP transmise à l'IGN | Acceptable (établissement public français), mentionné |
| 8 | Recherche d'adresse | Relayée par le serveur à l'IGN, sans IP, non stockée | Conforme, mentionné |
| 9 | Géolocalisation | Sur clic et autorisation du navigateur ; position recopiée dans l'URL | Conforme, mentionné ; voir recommandation R3 |
| 10 | Limitation de débit de l'API | IP en clé d'un compteur Redis d'une minute | Conforme (intérêt légitime, durée minimale), mentionné |
| 11 | Photos et logos | Copies locales servies par le site : aucune image tierce | Conforme |
| 12 | Données des élus | Données publiques officielles, votes = opinions politiques | Base légale documentée (art. 6.1.f, 9.2.e) |
| 13 | Collaborateurs parlementaires | Personnes privées | Conforme : à la demande, `noindex`, absents de l'API |
| 14 | Sources | Liste en prose dans le pied de page, sans licence ni lien | **Corrigé** : section « Sources et licences » liée depuis chaque page |

## Détail

### 1. Mentions légales

La LCEN impose à l'éditeur d'un site d'indiquer sa dénomination, son siège,
le responsable de la publication, un contact et l'identité de l'hébergeur
(nom, adresse, téléphone). Le site étant auto-hébergé, l'hébergeur est
l'association et son adresse celle du serveur : comme le domaine, elle
reste hors de git. Les valeurs sont lues dans `.env`
(`settings.MENTIONS_LEGALES`) ; une valeur vide s'affiche « à compléter »
pour qu'un oubli se voie. **À faire avant l'ouverture publique** :
renseigner `MENTIONS_SIEGE`, `MENTIONS_RNA`,
`MENTIONS_DIRECTEUR_PUBLICATION`, `MENTIONS_CONTACT`, `MENTIONS_HEBERGEUR`.

### 2. Information des personnes

- **Visiteurs** (art. 13) : traitements décrits un par un (recherche
  d'adresse, géolocalisation, fond de carte, limitation de débit, journaux),
  responsable, droits, réclamation CNIL.
- **Élus et collaborateurs** (art. 14, données non collectées auprès
  d'eux) : catégories de données, finalité, base légale, source,
  destinataires, conservation, droits. Les votes révèlent des opinions
  politiques (art. 9) : ils sont rendus publics par les élus eux-mêmes dans
  l'exercice de leur mandat (art. 9.2.e). L'information directe de chaque
  élu exigerait des efforts disproportionnés (art. 14.5.b) : la publication
  sur le site en tient lieu.

### 3. Documentation de l'API

Par défaut, drf-spectacular fait charger Swagger UI et Redoc depuis
`cdn.jsdelivr.net` en version `@latest`, et son gabarit Redoc charge Google
Fonts. Chaque visite transmettait l'adresse IP à ces services (situation
jugée illicite sans consentement pour Google Fonts, LG München, 2022), et
`@latest` exécutait n'importe quelle nouvelle version publiée. Désormais :
`drf-spectacular-sidecar` (statiques servis par WhiteNoise) et
`site/api_redoc.html`, qui retire Google Fonts. Testé dans
`apps/site/test_mentions_legales.py`.

### 4. Journaux

Caddy n'a pas de directive `log` : pas de journal d'accès côté proxy.
gunicorn journalisait la ligne de requête complète et le Referer, soit
l'adresse saisie dans « Trouver mes élus » et les coordonnées issues de la
géolocalisation. Son format d'accès (Dockerfile) ne garde plus que date,
méthode, chemin, statut, taille et durée. L'IP vue par gunicorn est celle de
Caddy : elle n'est de toute façon pas celle du visiteur.

Hors du site public, l'admin Django et pgAdmin manipulent des comptes
d'administration : réservés à l'équipe, hors du champ de cette page.

### 5 et 6. Cookies et stockage local

Aucun gabarit du site public n'utilise `{% csrf_token %}` ni la session :
aucun cookie n'est déposé (vérifié par test). Le stockage local `qvq-theme`
n'est écrit que sur choix explicite d'un thème et effacé au retour à
« Automatique » : finalité strictement liée à un service demandé, exemptée
de consentement. Pas de bandeau nécessaire.

### 7 à 10. Carte et recherche

- Fond de carte : les tuiles viennent de `data.geopf.fr`, chargées par le
  navigateur. L'IGN est un établissement public français, destinataire
  mentionné. Les proxifier supprimerait ce transfert, au prix de la bande
  passante du serveur (recommandation R2).
- Géocodage : appel serveur à serveur (`integrations/geocodage.py`), sans
  cache ni enregistrement de la requête.
- Géolocalisation : jamais automatique ; la position sert à une requête
  puis n'est pas conservée. La carte recopie son centre dans l'URL
  (`history.replaceState`), donc la position de l'utilisateur après
  géolocalisation : signalé sur la page.

### 12 et 13. Données publiées

Date et lieu de naissance des élus : publiés par les assemblées elles-mêmes
et nécessaires au rapprochement avec le RNE ; conservés. Collaborateurs :
déjà traités avec la prudence voulue (`collaborateurs_elu` : chargement à la
demande, `X-Robots-Tag: noindex`, aucun sérialiseur d'API).

## Photos officielles des élus : droits de réutilisation

Vérifié le 2026-12-18 sur les mentions légales de chaque institution. Ces
photos ne relèvent pas de la Licence Ouverte des données.

- **Parlement européen** (avis juridique, `europarl.europa.eu/legal-notice/fr/`) :
  réutilisation autorisée, même commerciale, sous trois conditions : intégrité
  de l'élément, mention « © Union européenne, [année] - Source : Parlement
  européen », et lien vers la page ou le fichier source. **Conforme** : la
  légende de la fiche élu porte cette mention (sans année, la source n'en
  donnant pas) et renvoie au fichier d'origine ; la copie n'est ni recadrée
  ni retouchée.
- **Assemblée nationale** (`assemblee-nationale.fr/dyn/info-site`, section
  « Multimédia ») : les photographies « ne peuvent être reproduits sans accord
  préalable », et jamais à des fins commerciales ou publicitaires. La page
  « Photos libres de droit » (`/presse/photos.asp`) ne couvre que les vues des
  bâtiments qu'elle liste, pas les portraits des députés. **Non conforme en
  l'état** : demander l'accord à `communication@assemblee-nationale.fr` avant
  l'ouverture, ou ne pas afficher ces portraits d'ici là.

## Recommandations restantes

- **R1 — Renseigner les `MENTIONS_*`** avant l'ouverture publique (bloquant
  pour la LCEN).
- **R2 — Proxifier les tuiles IGN** (optionnel) : supprimerait le dernier
  transfert d'IP à un tiers, à arbitrer contre la charge du serveur.
- **R3 — Arrondir les coordonnées recopiées dans l'URL** après
  géolocalisation (par exemple à 2 décimales, environ 1 km), ou ne pas les
  recopier dans ce cas.
- **R4 — Rotation des journaux Docker** (`logging.options.max-size` dans
  `docker-compose.yml`) : les journaux ne contiennent plus de donnée
  personnelle des visiteurs, mais leur durée de conservation reste illimitée.
- **R5 — Registre des traitements** (art. 30) : la dispense des structures
  de moins de 250 personnes ne s'applique pas à un traitement non
  occasionnel portant sur des opinions politiques, ce qui est le cas ici. Un
  registre court reprenant la section « Données personnelles » suffit.
- **R6 — En-têtes de sécurité** : ajouter une `Content-Security-Policy`
  limitant scripts, styles et images à `'self'` (plus `data.geopf.fr` pour
  les tuiles) empêcherait toute future inclusion tierce non revue.
