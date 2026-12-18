# Audit d'accessibilité RGAA 4.1.2

Auto-évaluation du site public (hors interface d'administration et
documentation de l'API), selon la méthode du RGAA 4.1.2 : 106 critères en 13
thèmes, chacun jugé conforme (C), non conforme (NC) ou non applicable (NA) sur
l'échantillon. Un critère est non conforme dès qu'une page de l'échantillon
échoue.

La page publique `/accessibilite/` (`site/accessibilite.html`) en est la
déclaration : à mettre à jour avec cette grille après chaque correction ou
évolution notable du site.

- **Date de l'audit** : 18 décembre 2026, branche `feature/CNIL`.
- **Résultat** : 57 critères conformes, 9 non conformes, 39 non applicables,
  1 non testé (8.2). **Taux de conformité : 86 %** (57 / 66 critères
  applicables et testés). Site **partiellement conforme**.

## Méthode et limites

- **Navigateur** : Chromium (navigateur intégré de l'outil de développement),
  Windows 11, thèmes clair et sombre.
- **Contrôles scriptés sur chaque page** (exécutés dans la page) : titres et
  leur hiérarchie, repères, lien d'évitement, images et SVG sans alternative,
  liens et boutons sans intitulé, champs sans étiquette, tableaux (titre,
  en-têtes, `scope`), identifiants dupliqués, `tabindex` positifs, éléments
  focusables masqués, références ARIA cassées, éléments interactifs imbriqués,
  contraste de tout texte visible (calcul WCAG) dans les deux thèmes,
  débordement horizontal à 320 px et avec l'espacement du texte du critère
  10.12.
- **Contrôles manuels** : parcours au clavier (ordre, visibilité du focus),
  relecture des gabarits et du JavaScript (carte, échiquier, hémicycle,
  fragments htmx, messages de statut).
- **Non réalisé** :
  - pas de passage au **lecteur d'écran** (NVDA, VoiceOver) : la restitution
    vocale est déduite du code, pas écoutée ;
  - pas de **validation W3C** du code (critère 8.2 non testé : le validateur
    n'est pas installé) ;
  - aucun outil automatique tiers (axe, Wave…).

Un audit par un organisme indépendant, avec lecteurs d'écran, reste
nécessaire pour une déclaration de conformité opposable.

## Échantillon

| Page | URL testée |
|------|-----------|
| Accueil (carte, échiquier, schéma de lecture) | `/` |
| Trouver mes élus (recherche, suggestions, carte) | `/circonscriptions/?q=Ajaccio` |
| Liste des élus (filtres, tri, pagination htmx) | `/elus/` |
| Fiche d'un député | `/elus/audrey-abadie-amiel/` |
| Fiche d'un élu local | `/elus-territoriaux/jacqueline-abati-064290a585/` |
| Liste des lois | `/lois/` |
| Fiche d'une loi (avec scrutins) | `/lois/donnees-fictives-projet-de-loi-sur-la-transition-energetique/` |
| Fiche d'une loi (parcours du texte) | `/lois/lapprobation-de-laccord-…-en-france/` |
| Liste des scrutins | `/scrutins/` |
| Fiche d'un scrutin (hémicycle, tableaux) | `/scrutins/2025-04-22-donnees-fictives-scrutin-sur-larticle-premier-…/` |
| Liste des partis | `/partis/` |
| Fiche d'un parti | `/partis/rn/` |
| Comprendre le site | `/comprendre/` |
| Mentions légales | `/mentions-legales/` |
| État des données | `/etat-des-donnees/` |
| Page introuvable (404) | gabarit `404.html`, relu |

Le pied de page (bloc « État des données », liens, sélecteur de thème) est
présent sur toutes les pages : ses défauts comptent pour toutes.

## Non-conformités

Par priorité de correction (impact sur l'usager, puis étendue).

| # | Critère | Constat | Pages | Correction proposée |
|---|---------|---------|-------|---------------------|
| 1 | **10.7** Focus visible | Dans le bloc « État des données », la ligne d'une source (`<summary>`) ne montre au focus qu'un changement de couleur du texte : le contour de focus du site est coupé par le `overflow-x: auto` du `<details>`. | Toutes (pied de page) | Porter le défilement sur un conteneur du tableau, pas sur le `<details>`. |
| 2 | **12.1** Deux systèmes de navigation | Seul le menu principal permet de parcourir le site : ni plan du site, ni moteur de recherche global. | Toutes | Ajouter une page « Plan du site » liée dans le pied de page. |
| 3 | **10.11** Pas de défilement horizontal à 320 px | (a) Fiche scrutin : le texte masqué des en-têtes triables du tableau « Votes par parti » s'échappe de son conteneur défilant et élargit la page à 576 px. (b) Le sommaire de « Comprendre » et des mentions légales est une ligne qui ne passe pas à la ligne (530 px). | Scrutin, Comprendre, Mentions légales | (a) `position: relative` sur `.tableau-defilant` (vérifié : la page revient à 320 px). (b) Permettre le retour à la ligne du sommaire. |
| 4 | **5.4** Titre des tableaux de données | Les tableaux du bloc « État des données » (un par source) et celui des tris par défaut de « Comprendre » n'ont pas de `<caption>`. | Toutes (pied de page), Comprendre | Ajouter une légende (`caption`), éventuellement masquée visuellement. |
| 5 | **9.1** Titres | `/etat-des-donnees/` n'a pas de titre de niveau 1. | État des données | Ajouter un `<h1>`. |
| 6 | **9.3** Listes | Le menu principal et les liens du pied de page sont des liens juxtaposés dans un `<nav>`, pas une liste `<ul>`. | Toutes | Structurer ces liens en `<ul>`. |
| 7 | **11.13** Finalité des champs | Le champ « adresse ou commune » de Trouver mes élus porte `autocomplete="off"` : la finalité du champ (adresse de l'usager) n'est pas exposée. | Accueil, Trouver mes élus | Indiquer `autocomplete="street-address"`, en vérifiant que la saisie automatique du navigateur ne gêne pas les suggestions. |
| 8 | **10.13** Contenus additionnels au survol | L'infobulle d'un siège de l'hémicycle ne se ferme pas avec Échap. | Scrutin | Fermer l'infobulle sur Échap. |
| 9 | **1.9** Légende d'image | La photo d'un élu et son crédit (`figure`/`figcaption`) ne sont pas reliés au sens du test 1.9.1 (`role="figure"` et `aria-label` reprenant la légende). | Fiches élu | Ajouter `role="figure"` et `aria-label` sur la `figure`. |

## Grille complète

### 1. Images

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 1.1 Image porteuse d'information avec alternative | C | Photos (« Photo officielle de … »), hémicycle (`role="img"` + `title`). |
| 1.2 Image de décoration ignorée | C | Logo du site, repères de couleur, barres de répartition en `alt=""` ou `aria-hidden`. |
| 1.3 Alternative pertinente | C | |
| 1.4 CAPTCHA ou image-test : alternative identifiant sa nature | NA | Aucun CAPTCHA. |
| 1.5 CAPTCHA : autre forme d'accès | NA | |
| 1.6 Description détaillée si nécessaire | C | Hémicycle : tableaux « Votes par parti » et « Votes des élus » ; carte : fiche du territoire et recherche par adresse. |
| 1.7 Description détaillée pertinente | C | |
| 1.8 Image texte remplacée par du texte stylé | NA | Pas d'image texte (le logo est un logotype). |
| 1.9 Légende correctement reliée | **NC** | Voir non-conformité 9. |

### 2. Cadres

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 2.1 Cadre avec titre | NA | Aucun `iframe`. |
| 2.2 Titre de cadre pertinent | NA | |

### 3. Couleurs

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 3.1 Information pas donnée par la couleur seule | C | Badges et votes portent un texte ; carte et échiquier ont une alternative textuelle (fiche, liste des partis). |
| 3.2 Contraste texte / fond suffisant | C | Aucun texte sous 4,5:1 (3:1 pour les grands textes), thèmes clair et sombre. |
| 3.3 Contraste des composants et éléments graphiques | C | Couleurs de vote ≥ 3:1 dans les deux thèmes ; contour de focus en couleur primaire pleine. Les couleurs officielles des partis (carte, échiquier) ne sont pas seules porteuses de l'information. |

### 4. Multimédia

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 4.1 à 4.13 | NA | Ni audio, ni vidéo, ni animation porteuse d'information. |

### 5. Tableaux

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 5.1 Tableau complexe avec résumé | NA | Tableaux simples uniquement. |
| 5.2 Résumé pertinent | NA | |
| 5.3 Tableau de mise en forme linéarisé | NA | Aucun tableau de mise en forme. |
| 5.4 Tableau de données avec titre | **NC** | Voir non-conformité 4. |
| 5.5 Titre de tableau pertinent | C | Là où il existe (« Élus, page 1 sur 19 », « Votes par parti »…). |
| 5.6 En-têtes déclarés | C | |
| 5.7 En-têtes correctement associés | C | `scope` sur tous les `th`. |
| 5.8 Tableau de mise en forme sans élément de données | NA | |

### 6. Liens

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 6.1 Lien explicite | C | Aucun lien vague ; liens externes signalés par une flèche doublée d'un texte masqué. |
| 6.2 Lien avec intitulé | C | |

### 7. Scripts

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 7.1 Script compatible avec les technologies d'assistance | C | Suggestions en `combobox`, choix du territoire en `radiogroup`, légende repliable (`aria-expanded`/`aria-controls`). Déduit du code : non vérifié au lecteur d'écran. |
| 7.2 Alternative au script pertinente | C | Échiquier, barres de répartition et sièges réservés à la souris (`tabindex="-1"`, `aria-hidden`), doublés d'une liste de liens. |
| 7.3 Script contrôlable au clavier | C | Carte : alternative par la recherche d'adresse. |
| 7.4 Changement de contexte signalé | C | Les filtres mettent à jour les résultats sur place, sans changement de contexte. |
| 7.5 Messages de statut restitués | C | `role="status"` sur les résultats de liste, la carte et la recherche. |

### 8. Éléments obligatoires

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 8.1 Type de document | C | |
| 8.2 Code valide | **Non testé** | Pas de validateur W3C. Contrôles partiels sans défaut : identifiants uniques, pas d'élément interactif imbriqué, références ARIA valides. |
| 8.3 Langue par défaut | C | `lang="fr"`. |
| 8.4 Langue pertinente | C | |
| 8.5 Titre de page | C | |
| 8.6 Titre de page pertinent | C | « [Contenu] — Qui Vote Quoi ». |
| 8.7 Changement de langue indiqué | C | Pas de passage en langue étrangère dans l'échantillon. |
| 8.8 Code de langue valide | C | |
| 8.9 Balises pas utilisées à des fins de présentation | C | |
| 8.10 Sens de lecture | NA | |

### 9. Structuration

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 9.1 Information structurée par des titres | **NC** | Voir non-conformité 5 ; hiérarchie sans saut ailleurs. |
| 9.2 Structure du document cohérente | C | `header`, `nav`, `main`, `footer` présents et uniques. |
| 9.3 Listes correctement structurées | **NC** | Voir non-conformité 6. |
| 9.4 Citations identifiées | C | Exposés sommaires en `blockquote`. |

### 10. Présentation

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 10.1 Présentation par feuilles de style | C | Pas d'attribut de présentation ; styles en ligne réservés aux données (largeurs, couleurs de parti). |
| 10.2 Contenu visible présent sans CSS | C | |
| 10.3 Information compréhensible sans CSS | C | Le schéma de lecture est une liste ordonnée : l'ordre ne dépend pas des flèches. |
| 10.4 Texte lisible à 200 % | C | Vérifié par la consultation à 320 px. |
| 10.5 Couleurs de texte et de fond déclarées ensemble | C | |
| 10.6 Liens visibles dans le texte | C | Liens soulignés. |
| 10.7 Focus visible | **NC** | Voir non-conformité 1 ; contour de 2 px partout ailleurs. |
| 10.8 Contenus cachés ignorés | C | |
| 10.9 Information pas donnée par la forme, la taille ou la position seule | C | |
| 10.10 Idem, mise en œuvre | C | |
| 10.11 Consultation à 320 px sans défilement horizontal | **NC** | Voir non-conformité 3 ; tableaux larges dans un conteneur défilant (exception admise). |
| 10.12 Espacement du texte modifiable sans perte | C | Aucun contenu tronqué ou masqué. |
| 10.13 Contenus additionnels au survol ou au focus contrôlables | **NC** | Voir non-conformité 8. |
| 10.14 Contenus additionnels CSS accessibles au clavier | NA | |

### 11. Formulaires

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 11.1 Champ avec étiquette | C | |
| 11.2 Étiquette pertinente | C | |
| 11.3 Même fonction, même étiquette | C | |
| 11.4 Étiquette accolée au champ | C | |
| 11.5 Champs de même nature regroupés | C | |
| 11.6 Regroupement avec légende | NA | |
| 11.7 Légende pertinente | NA | |
| 11.8 Listes de choix regroupées | C | |
| 11.9 Intitulé de bouton pertinent | C | |
| 11.10 Contrôle de saisie | NA | Pas de champ obligatoire ni de format imposé. |
| 11.11 Suggestions de correction | NA | |
| 11.12 Données financières, juridiques ou personnelles modifiables | NA | |
| 11.13 Finalité d'un champ déduite | **NC** | Voir non-conformité 7. |

### 12. Navigation

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 12.1 Deux systèmes de navigation | **NC** | Voir non-conformité 2. |
| 12.2 Menu et barres de navigation au même endroit | C | |
| 12.3 Plan du site pertinent | NA | Pas de plan du site. |
| 12.4 Plan du site atteignable de façon identique | NA | |
| 12.5 Moteur de recherche atteignable de façon identique | NA | |
| 12.6 Zones de regroupement identifiables | C | Repères ARIA natifs ; les `nav` secondaires sont nommées. |
| 12.7 Lien d'évitement | C | « Aller au contenu ». |
| 12.8 Ordre de tabulation cohérent | C | Aucun `tabindex` positif. |
| 12.9 Pas de piège au clavier | C | |
| 12.10 Raccourcis d'une seule touche contrôlables | C | Ceux de la carte n'agissent que quand elle a le focus. |
| 12.11 Contenus additionnels atteignables au clavier | C | |

### 13. Consultation

| Critère | Résultat | Remarque |
|---------|----------|----------|
| 13.1 Limite de temps contrôlable | NA | |
| 13.2 Nouvelle fenêtre seulement à l'initiative de l'usager | C | Aucun `target="_blank"`. |
| 13.3 Document bureautique avec version accessible | NA | |
| 13.4 Version accessible équivalente | NA | |
| 13.5 Contenu cryptique avec alternative | NA | |
| 13.6 Alternative pertinente | NA | |
| 13.7 Pas de flash | C | |
| 13.8 Contenu en mouvement contrôlable | NA | Animations limitées et coupées sous `prefers-reduced-motion`. |
| 13.9 Consultation quelle que soit l'orientation | C | |
| 13.10 Gestes complexes doublés | C | Carte : boutons de zoom et recherche par adresse. |
| 13.11 Actions au pointeur annulables | C | |
| 13.12 Fonctionnalités au mouvement de l'appareil | NA | |
