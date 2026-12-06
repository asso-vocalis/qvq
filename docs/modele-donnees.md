# Modèle de données

Diagramme UML (entité-relation) du schéma de base de données dans son état
actuel, généré à partir des modèles Django (`backend/apps/*/models.py`).

**À tenir à jour à chaque modification de modèle** (nouveau champ, nouvelle
table, nouvelle relation) : toute migration qui change le schéma doit
s'accompagner d'une mise à jour de ce fichier dans la même merge request —
voir `CLAUDE.md`, "Schéma de la base de données". Un diagramme qui dérive du
schéma réel est pire que pas de diagramme du tout.

Seules les relations réellement portées par une contrainte `ForeignKey`/
`ManyToManyField` sont représentées par un trait — voir la section "Clés de
rapprochement sans FK" plus bas pour les cas volontairement absents du
schéma malgré un lien logique.

```mermaid
erDiagram
    Elu ||--o{ AppartenancePartis : "appartient à"
    Parti ||--o{ AppartenancePartis : "regroupe"
    Parti ||--o| LogoParti : "a pour logo"
    Elu ||--o{ Vote : "vote"
    Scrutin ||--o{ Vote : "reçoit"
    Loi ||--o{ Scrutin : "regroupe"
    Elu ||--o{ RoleLoi : "auteur/rapporteur"
    Loi ||--o{ RoleLoi : "porté par"
    Loi ||--o{ EtapeLoi : "parcours"
    Scrutin |o--o{ EtapeLoi : "décision votée"
    Loi }o--o{ Thematique : "classée dans"
    Thematique ||--o{ MotCle : "définie par"
    CollectiviteTerritoriale ||--o{ EluTerritorial : "rattache"
    Circonscription ||--o{ TerritoireSenatorial : "découpée en"
    Circonscription ||--o{ PaysFrancaisEtranger : "regroupe"
    Elu ||--o{ MembreCommission : "siège dans"
    Commission ||--o{ MembreCommission : "compte"
    Elu ||--o{ MembreGroupe : "participe à"
    GroupeParlementaire ||--o{ MembreGroupe : "compte"
    Elu ||--o{ Collaborateur : "emploie"
    Elu |o--o{ EluTerritorial : "mandats locaux"
    Elu ||--o| PhotoElu : "photo copiée"

    Elu {
        string nom
        string prenom
        string chambre "AN, SENAT ou UE"
        string circonscription "libellé source, non structuré"
        string departement_nom "clé de rapprochement avec Circonscription.departement_nom, PAS de FK"
        int numero_circonscription "députés uniquement, null pour un sénateur"
        string identifiant_source UK "clé de rapprochement open data"
        date date_debut_mandat
        date date_fin_mandat "peut être null même pour un ancien élu, voir mandat_en_cours"
        boolean mandat_en_cours "positionné explicitement par chaque tâche d'import, jamais dérivé de date_fin_mandat"
        string slug UK "URL front, généré une fois à la création"
        date date_naissance "null si la source ne la publie pas"
        string lieu_naissance "« Ville (Département) », ou pays hors de France"
        string profession
        string email "vide si non public"
        string url_hatvp "déclarations d'intérêts, AN uniquement"
        string url_wikipedia "article fr.wikipedia, trouvé par Wikidata depuis l'identifiant officiel"
        string url_photo_source "PE : donnée ; AN : reconstruite depuis l'uid ; jamais affichée, voir PhotoElu"
    }

    Commission {
        string identifiant_source UK "AN : uid de l'organe ; Sénat : SENAT:slug du libellé"
        string chambre "AN ou SENAT"
        string libelle
        string libelle_abrege
    }

    MembreCommission {
        int elu FK
        int commission FK
        string qualite "Membre, Présidente... ; vide au Sénat"
        date date_debut "null au Sénat"
    }

    GroupeParlementaire {
        string identifiant_source UK "uid de l'organe AN"
        string type "GE (études), GEVI (études, vocation internationale) ou GA (amitié)"
        string libelle
    }

    MembreGroupe {
        int elu FK
        int groupe FK
        string qualite "Membre, Présidente..."
    }

    Collaborateur {
        int elu FK
        string civilite
        string prenom
        string nom "personne privée : ni recherche, ni API, ni admin, page noindex"
    }

    PhotoElu {
        int elu PK, FK "OneToOne"
        binary contenu "copie locale servie par le site, aucune image tierce"
        string type_mime
        string url_source "adresse copiée ; changée, la copie est refaite"
        string empreinte "sha256, servi en ETag"
        datetime mise_a_jour
    }

    Parti {
        string nom UK
        string sigle UK
        string couleur "hex, usage front uniquement"
        string slug UK "URL front, généré une fois à la création"
        int position_politique "-100 (gauche) à 100 (droite), 0 par défaut ; saisie manuelle admin, aucune source open data"
        string identifiant_an "organe AN (PO…), adresse de la page officielle"
        text declaration "déclaration politique, saisie admin"
    }

    LogoParti {
        int parti PK, FK
        bytes contenu "PNG, JPEG ou WebP déposé dans l'admin, 500 Ko max"
        string type_mime "déduit des premiers octets"
        string empreinte "sha256, servi en ETag"
        datetime mise_a_jour
    }

    AppartenancePartis {
        int elu FK
        int parti FK
        date date_debut
        date date_fin "null = appartenance en cours"
        string qualite "fonction dans le groupe (AN), ex. Présidente"
    }

    Scrutin {
        string titre
        text description
        string chambre "AN, SENAT ou UE"
        string periode "législature AN (17) ou session Sénat (2020), blank UE"
        date date_scrutin
        string resultat "ADOPTE / REJETE, blank si non importé"
        text expose_sommaire "justification de l'auteur, uniquement pour une partie des amendements AN"
        string type_scrutin "AN : ORDINAIRE / SOLENNEL / TRIBUNE / MOTION_CENSURE / CONGRES, blank Sénat/UE"
        int loi FK "null : la source ne rattache pas tous les scrutins"
        string identifiant_source UK "clé de rapprochement open data"
        string url_source "lien vers le compte-rendu officiel"
        string slug UK "URL front, généré une fois à la création"
    }

    Loi {
        string titre
        string chambre "AN ou SENAT"
        string identifiant_source UK "clé de rapprochement open data"
        string identifiant_senat UK "null : pas de dossier au Sénat ; slug senat.fr du même texte, clé de fusion"
        string url_source "lien vers le dossier législatif officiel"
        string nature "procédure du dossier AN (Proposition de loi ordinaire...), blank sans dossier AN"
        text synthese "PE : synthèse officielle du texte adopté (OEIL), blank sinon"
        string slug UK "URL front, généré une fois à la création"
        string statut "dérivé des étapes (EN_COMMISSION, PROMULGUEE, NON_ABOUTI...), blank sans étapes (Sénat seul)"
        string statut_chambre "AN / SENAT : où se trouve le texte, blank si sans objet"
    }

    EtapeLoi {
        int loi FK
        string identifiant_source UK "uid de l'acte législatif (SNDL-... si lu dans dosleg), clé de l'upsert"
        string code_acte "code brut de la source (AN1-COM-FOND-REUNION...), interprété pour Loi.statut"
        string libelle
        string phase "lecture de rattachement, dénormalisée"
        string chambre "AN / SENAT, blank pour CMP/Conseil constitutionnel/promulgation"
        string organe "nom de la commission, dénormalisé"
        date date "future pour une réunion déjà inscrite à l'agenda"
        int ordre "départage les étapes d'un même jour (tri date, ordre)"
        string conclusion "issue d'une décision, blank sinon"
        string texte "référence AN du texte adopté / de la commission / déposé, blank sans texte ; le lien s'en déduit"
        int scrutin FK "null : décision sans scrutin public (main levée)"
    }

    Vote {
        int elu FK
        int scrutin FK
        string position "POUR / CONTRE / ABSTENTION / ABSENT"
        bool absence_deduite "True si ABSENT vient d'un calcul par complément (source sans liste d'absents, ex: Parlement européen), pas d'une donnée officielle"
        smallint siege "nullable : numéro du siège au moment du vote (AN numPlace, Sénat siege), absent au Parlement européen et dans les archives anciennes"
        bool par_delegation "nullable : vote confié à un collègue (AN parDelegation) ; null = inconnu (Sénat, Parlement européen)"
    }

    RoleLoi {
        int elu FK "portée AN uniquement"
        int loi FK
        string role "AUTEUR / RAPPORTEUR / RAPPORTEUR_AVIS / RAPPORTEUR_SPECIAL / RAPPORTEUR_GENERAL"
    }

    Thematique {
        string code UK "référencé par l'URL de filtre front (?thematique=<code>)"
        string nom
        int ordre "ordre d'affichage front, 'Autre / non classé' toujours en dernier"
    }

    MotCle {
        int thematique FK
        string mot "sous-chaîne recherchée dans Loi.titre (insensible à la casse), éditable depuis l'admin"
    }

    EluTerritorial {
        string echelon "COMMUNE / EPCI / DEPARTEMENT / REGION"
        string nom
        string prenom
        date date_naissance "composant de la clé de rapprochement synthétique"
        string commune_code
        string commune_nom
        string epci_siren "EPCI uniquement"
        string epci_nom
        string canton_code "DEPARTEMENT uniquement"
        string canton_nom
        string departement_code "vide pour REGION, voir region_code"
        string departement_nom
        string region_code "REGION uniquement"
        string region_nom
        string fonction "texte source verbatim, jamais réécrit"
        boolean fonction_executive
        date date_debut_mandat
        string identifiant_source UK "hash sha1 synthétique : le RNE ne fournit aucun identifiant stable par élu"
        date derniere_vue_le "pas de date de fin de mandat dans le RNE, sert à repérer un élu disparu des imports"
        int collectivite FK "nullable : couverture DILA partielle, surtout pour DEPARTEMENT/REGION"
        int elu FK "nullable : parlementaire en mandat qui est la même personne"
        string slug UK "URL front, généré une fois à la création"
    }

    CommuneReferentiel {
        string commune_code UK
        string departement_code
        string region_code
        string canton_code "pivot commune → canton pour résoudre un point géographique, PAS de FK"
    }

    CollectiviteTerritoriale {
        string echelon
        string nom
        string code_insee_commune "commune de rattachement, PAS un code département/région direct"
        string siren "SIREN pour EPCI ; pas toujours fiable pour une mairie (qualité source DILA)"
        string adresse_ligne
        string telephone
        string email
        string site_web
        string identifiant_dila UK "identifiant stable fourni par la source (contrairement à EluTerritorial)"
        date derniere_vue_le
    }

    Region {
        string code UK "code INSEE de région"
        string nom
        string parti_code "parti majoritaire, DÉNORMALISÉ (recalculer_cartes_politiques)"
        string parti_couleur "couleur de la carte, lue par le front"
        int parti_sieges "sièges tenus sur ce territoire"
        int sieges_total "sièges du parti majoritaire sur le total des sièges"
        json sieges_par_parti "sigle -> {AN, SENAT} -> sièges, tous partis (légende)"
        geometry geometrie "MultiPolygon, SRID 4326"
    }

    Departement {
        string code UK "code INSEE de département"
        string nom
        string region_code "code région, PAS de FK"
        string parti_code "parti majoritaire, DÉNORMALISÉ"
        string parti_couleur
        int parti_sieges
        int sieges_total
        json sieges_par_parti "comme Region"
        geometry geometrie "MultiPolygon, SRID 4326"
    }

    Epci {
        string code UK "SIREN, fourni tel quel par la source"
        string nom
        string parti_code "parti majoritaire, DÉNORMALISÉ"
        string parti_couleur
        int parti_sieges
        int sieges_total
        geometry geometrie "MultiPolygon, SRID 4326"
    }

    Commune {
        string code UK "code INSEE de commune"
        string nom
        string departement_code "PAS de FK"
        string region_code "PAS de FK"
        string epci_code "SIREN, PAS de FK"
        string[] circonscription_codes "circonscriptions de ses bureaux de vote, PAS de FK, précalculé"
        string parti_code "parti majoritaire, DÉNORMALISÉ"
        string parti_couleur
        int parti_sieges
        int sieges_total
        geometry geometrie "MultiPolygon, SRID 4326"
    }

    Circonscription {
        string code UK "<departement_code><numero>, clé source Ministère de l'Intérieur"
        string departement_code
        string departement_nom "clé de rapprochement avec Elu.departement_nom, PAS de FK"
        int numero
        string parti_code "parti du député, DÉNORMALISÉ"
        string parti_couleur
        int parti_sieges
        int sieges_total
        geometry geometrie "MultiPolygon, SRID 4326, null = aucun contour publié"
    }

    PaysFrancaisEtranger {
        string nom UK "pays de résidence, valeur du sélecteur de Trouver mes élus"
    }

    TerritoireSenatorial {
        string departement_nom "clé de rapprochement avec Elu.departement_nom (sénateurs)"
        geometry geometrie "MultiPolygon, SRID 4326, partie de la circonscription"
    }
```

## Points structurants

- **`AppartenancePartis` plutôt qu'une simple FK `Elu.parti`** : un élu peut
  changer de groupe en cours de mandat (transfuge, exclusion, scission d'un
  groupe...). Une FK simple ne capturerait que l'appartenance courante et
  afficherait une étiquette politique fausse pour les scrutins passés, votés sous
  une autre étiquette. Historiser (`date_debut`/`date_fin`) permet de reconstituer
  l'appartenance exacte au moment de chaque scrutin.
- **`identifiant_source` unique sur `Elu`/`Scrutin`/`Loi`/`EluTerritorial`/
  `CollectiviteTerritoriale`** : c'est la clé de rapprochement lors des imports
  périodiques depuis les sources open data. Le nom d'un élu ou le titre d'un
  scrutin ne sont pas des identifiants fiables (homonymies, reformulations) ;
  l'identifiant fourni par la source, lui, est stable — sauf le RNE
  (`EluTerritorial`), qui n'en fournit aucun : `identifiant_source` y est un
  hash synthétique calculé sur plusieurs champs, voir le modèle.
- **Contrainte d'unicité `(elu, scrutin)` sur `Vote`** : un élu n'a qu'une seule
  position par scrutin. Empêche les doublons en cas de ré-import.
- **`slug` sur `Elu`/`Parti`/`Scrutin`/`Loi`/`EluTerritorial`, généré une seule
  fois à la création** (voir `save()` de chaque modèle) : donne des URLs
  lisibles côté front sans jamais changer après coup, pour ne pas casser un lien
  déjà partagé/indexé par un moteur de recherche si le nom source est corrigé plus
  tard. `Scrutin.slug` est préfixé par la date (`titre` n'est pas unique).
- **`Loi` regroupe les scrutins par dossier législatif** : un citoyen pense "la
  loi sur X", pas "le scrutin n°1425" — grouper permet de naviguer par texte de
  loi plutôt que scrutin par scrutin. `Scrutin.loi` est **nullable** : la source
  ne rattache qu'une partie des scrutins à un dossier (motions, votes de
  procédure, et une partie des amendements en sont dépourvus).
- **`EtapeLoi` (étapes d'un dossier législatif)** : dépôt, commission,
  séance, navette, CMP, Conseil constitutionnel, promulgation, importées de
  l'archive "dossiers législatifs" de l'AN (étapes au Sénat d'un texte AN
  comprises). Existe parce que l'essentiel du travail sur un texte se fait
  sans scrutin public nominatif (commission, votes à main levée).
  `Loi.statut`/`statut_chambre` en sont dérivés et dénormalisés (tri et
  filtre de la liste des lois). Une `Loi` peut désormais n'avoir aucun
  `Scrutin` : l'import des étapes crée la `Loi` de tout texte de loi AN
  examiné.
- **Une loi = une fiche, même examinée par les deux chambres** (2026-09-23) :
  `Loi.identifiant_senat` relie une `Loi` AN au dossier du même texte au
  Sénat ; la `Loi(chambre="SENAT")` correspondante y est fusionnée
  (scrutins et rôles déplacés, puis suppression). `Loi.chambre` reste donc
  la chambre du dossier source (AN pour une loi fusionnée), pas "la" chambre
  du texte. L'adresse de la fiche Sénat supprimée n'est pas redirigée (site
  pas encore partagé ni référencé au moment de la fusion).
- **`RoleLoi` (auteur/rapporteur d'une loi)**, rempli par deux connecteurs
  indépendants (un par chambre, même principe que `Loi`/`Scrutin`) : AN
  (archive "dossiers législatifs", `acteurRef` structuré) et Sénat (texte
  libre de `dossier-legislatif`, rapprochement par nom). Un seul rôle
  "Auteur" couvre tous les signataires d'une proposition, sans distinguer de
  "premier signataire".
- **`Thematique`/`MotCle` (choix collectif du 2026-09-09)** : classification
  automatique d'une `Loi` par thème de politique publique, à partir de règles
  de mots-clés sur son titre (voir `apps.scrutins.tasks.
  assigner_thematiques_lois`). `Loi.thematiques` est un `ManyToMany` (un
  texte peut relever de plusieurs thèmes). Les mots-clés eux-mêmes vivent en
  base (`MotCle`, éditable depuis l'admin) plutôt que dans un dict en dur
  dans le code, pour permettre un ajustement sans déploiement.
- **`EluTerritorial` séparé de `Elu`** : forme de mandat différente
  (rattachement à une collectivité plutôt qu'à une chambre), source
  différente (RNE plutôt qu'AN/Sénat), et pas de position de vote associée
  pour l'instant (le RNE ne couvre que l'identité et le mandat, pas les
  délibérations des conseils) — voir `docs/architecture.md`.
- **`CollectiviteTerritoriale` séparée de `EluTerritorial`** : une
  collectivité a un seul contact partagé par tous ses élus (les dupliquer
  sur chaque conseiller serait redondant), et ce découplage permet de
  requêter les collectivités indépendamment des élus — même principe que
  `Parti` pour `Elu`.
- **Un modèle par échelon cartographique (`Region`, `Departement`, `Epci`,
  `Commune`) plutôt qu'une table unique `Territoire(niveau, ...)`** : les
  quatre échelons ont exactement la même forme (code, nom, contour) mais
  n'ont **aucune** clé étrangère entre eux — un EPCI ne référence pas son
  département, une région ne connaît pas ses départements. Les engloberants
  sont portés par les champs de rattachement (`Commune.departement_code`,
  `epci_code`, `region_code`, `Departement.region_code`), ce qui évite les
  tables de relation sans rien retirer à l'affichage : la carte demande un
  échelon et une zone, jamais un arbre. Un modèle générique aurait imposé de
  filtrer sur une chaîne pour retrouver un modèle, là où quatre classes
  s'échangent dans un simple dict (`apps.site.views.carte.MODELES_PAR_NIVEAU_CARTE`).
- **`Commune` (carte) et `CommuneReferentiel` (COG) sont deux tables
  distinctes** malgré leur clé commune (`code` / `commune_code`) : la
  première porte la géométrie pour l'affichage, la seconde le canton, qui
  n'existe que pour le rapprochement électoral (`EluTerritorial`). Les fusionner
  obligerait `apps.elus_territoriaux` à dépendre de la carte, et l'inverse ;
  la duplication se limite à trois codes par commune.
- **Géométries issues de deux sources distinctes** : `Circonscription` vient
  du Ministère de l'Intérieur (découpage électoral, contours téléchargeables
  mais sans permalien data.gouv.fr), les quatre modèles `territoires` d'Etalab
  (ADMIN EXPRESS/IGN, découpage administratif officiel). Les deux jeux de
  limites ne coïncident pas et ne sont jamais mélangés : la carte affiche
  l'un **ou** l'autre, jamais leur intersection.
- **Colonnes de couleur politique dénormalisées** (`parti_code`,
  `parti_couleur`, `parti_sieges`, `sieges_total` sur les cinq modèles
  cartographiques, `sieges_par_parti` sur `Region` et `Departement` — les
  seuls échelons dont les sièges s'additionnent sans compter deux fois un
  député —, plus `Commune.circonscription_codes`) : aucune clé
  étrangère, réécrites en bloc par
  `apps.territoires.tasks.recalculer_cartes_politiques`, à relancer après
  chaque import d'élus. Choix de performance assumé, du même type que `Loi.statut`
  vis-à-vis de `EtapeLoi` : la carte a besoin de la couleur de chaque territoire
  affiché, et la calculer à la volée coûtait 1,69 s sur les circonscriptions à
  l'échelle nationale et 0,79 s sur les EPCI (jointure spatiale par
  circonscription visible). Précalculée, la lecture est une simple colonne :
  l'endpoint répond en 0,09 s et 0,04 s.
- **Deux migrations `0002` sur `apps.circonscriptions`** : nos colonnes de
  couleur d'un côté, `TerritoireSenatorial` puis les données « Français de
  l'étranger » de l'autre. Django refusait de migrer (« multiple leaf nodes »).
  La nôtre est renumérotée en `0005_circonscription_parti_code_and_more`,
  chaînée sur `0004_francais_etranger` pour garder un graphe linéaire. Les
  colonnes ajoutées n'ont aucun rapport avec ces tables : l'ordre ne change
  rien au résultat. Le détail est dans la migration elle-même — c'est le
  genre de collision qui se reproduira tant que deux branches touchent
  `circonscriptions` en parallèle.

## Clés de rapprochement sans FK

Deux rapprochements existent en pratique mais ne sont **volontairement pas**
des `ForeignKey` (donc absents des traits du diagramme ci-dessus) :

- **`Elu.departement_nom` ↔ `Circonscription.departement_nom`** : les mandats
  AN ne portent que le nom du département (pas de code INSEE), et un
  sénateur n'est rattaché à aucune circonscription précise (juste un
  département) — une vraie FK serait soit impossible (sénateur), soit
  fragile (jointure par nom plutôt que code). La résolution se fait en code
  applicatif (`apps.site`), pas au niveau base. Pour les sénateurs, la clé
  est celle du `TerritoireSenatorial` contenant le point quand la
  circonscription en a (Saint-Barthélemy et Saint-Martin : un sénateur par
  île), sinon `Circonscription.departement_nom`
  (`Circonscription.territoire_senatorial()`).
- **`EluTerritorial.canton_code`/`departement_code`/... ↔
  `CommuneReferentiel`** : le RNE donne le canton/département/région de
  l'élu, mais pas la relation inverse commune → canton nécessaire pour
  résoudre un point géographique (adresse ou carte) vers ses élus.
  `CommuneReferentiel` sert de pivot, interrogé par code en code applicatif,
  pas via une FK Django.
