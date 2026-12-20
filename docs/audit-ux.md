# Audit UX du site

Parcours de chaque type de page (accueil, « Trouver mes élus », listes et
fiches des élus, lois, scrutins et partis, fiche d'un élu local, pages
d'information), sur ordinateur et sur mobile (375 px de large), et test du
parcours principal : chercher ses élus depuis l'accueil.

- **Date** : 20 décembre 2026, branche `feature/conformite-et-transparence`.
- **Limite** : la base locale ne contenait que des scrutins de test
  (« [Données fictives] ») ; les pages de scrutins et de votes n'ont pas été
  jugées sur un volume réel. Vérifier aussi qu'aucune de ces données de test
  n'est présente en production : elles s'affichent sur les fiches de vrais
  députés.
- **Non vérifié** : un code postal couvrant plusieurs circonscriptions est-il
  signalé au visiteur ? (« 34000 » n'a affiché qu'une circonscription.)

Le site est déjà solide : fiches d'élus claires et complètes, navigation
cohérente, lecture confortable dans les deux thèmes. Les problèmes se
concentrent sur le parcours « Qui vous représente ? » et sur le mobile.

## Suivi

| # | Lot | Constat | Statut |
|---|-----|---------|--------|
| 1 | 1 | Entrée et « Rechercher » sans effet visible | À faire |
| 2 | 1 | Le maire n'apparaît pas directement | À faire |
| 3 | 1 | Libellés bruts dans la fiche territoire | À faire |
| 4 | 1 | Adresse de l'accueil réécrite au chargement | À faire |
| 5 | 2 | Résultat d'un scrutin sous l'hémicycle | À faire |
| 6 | 2 | Fiche d'un élu local presque vide | À faire |
| 7 | 2 | « Tout dérouler (0 étapes) » | À faire |
| 8 | 3 | Pas de parti dans la liste des élus | À faire |
| 9 | 3 | Filtres qui remplissent le premier écran sur mobile | À faire |
| 10 | 3 | Colonne « Statut » des lois hors écran sur mobile | À faire |
| 11 | 3 | Filtre « Échelon » tronqué | À faire |
| 12 | 3 | Onglets vides affichés | À faire |
| 13 | 4 | Bloc « État des données » trop lourd | **Fait** |
| 14 | 4 | Accueil trop long, chiffre obscur | À faire |
| 15 | 4 | Pas de recherche globale | À faire |

## Lot 1 : le parcours « Qui vous représente ? »

C'est la promesse de la page d'accueil : la priorité.

1. **Entrée et « Rechercher » sans effet visible.** Après avoir tapé un code
   postal, la touche Entrée et le bouton laissent la liste de suggestions
   telle quelle ; il faut repérer et cliquer la bonne suggestion.
   → Entrée et le bouton ouvrent directement le premier résultat.
2. **Le maire n'apparaît pas directement.** L'accueil promet « votre maire »,
   mais il faut déplier « Conseil municipal » pour le trouver.
   → Afficher le maire en premier dans les élus locaux.
3. **Libellés bruts dans la fiche territoire** :
   - « parti inconnu » sous les sénateurs sans parti connu → ne rien écrire ;
   - « élu(s) », « ancien(s) » → accorder au nombre ;
   - noms d'intercommunalités repris de la source sans accents ni
     dédoublonnage (« Metropole Montpellier Mediterranee Metropole »).
4. **Adresse de l'accueil réécrite au chargement** (`/?lat=…&lon=…&zoom=…`) :
   un lien copié ou partagé emporte ces coordonnées.
   → Ne les écrire dans l'adresse qu'après une action du visiteur.

## Lot 2 : les pages de détail

5. **Scrutin : résultat trop bas.** « Adopté » ou « Rejeté » et les chiffres
   viennent après l'hémicycle ; sur mobile, plus d'un écran plus bas.
   → Mettre le résultat sous le titre.
6. **Fiche d'un élu local presque vide** : nom en majuscules (tel que le
   publie le Répertoire national des élus), la commune, rien d'autre.
   → Ajouter fonction et mandat, un lien vers les autres élus du territoire,
   et écrire le nom comme pour les parlementaires.
7. **Frise d'une loi** : le bouton « Tout dérouler (0 étapes) » s'affiche
   sans rien à dérouler. → Le masquer dans ce cas.

## Lot 3 : les listes et le mobile

8. **Pas de parti dans la liste des élus.** → Colonne « Parti », en texte
   (pas de photos ni de grille).
9. **Sur mobile, les filtres remplissent le premier écran** ; sur `/lois/`,
   le premier résultat est en dessous. → Filtres repliables sur mobile, avec
   le nombre de filtres actifs.
10. **Sur mobile, la colonne « Statut » des lois sort de l'écran**, et ses
    étiquettes sont longues (« Discussion entamée en séance à
    l'Assemblée »). → Les raccourcir et les placer sous le titre.
11. **Filtre « Échelon » tronqué** (« National (Assemblé… »).
12. **Onglets vides affichés** (par exemple « Sénat 0 » sur la page des
    partis). → Masquer les onglets sans contenu.

## Lot 4 : l'ensemble du site

13. **Fait.** Le bloc « État des données » listait chaque source sur toutes
    les pages et écrasait les pages courtes, avec des mentions inquiétantes
    (« Incomplet », « jamais mise à jour »). Il tient désormais en une ligne
    de résumé ; le détail, aux libellés adoucis (« Partiel », « Pas encore
    importé »), est sur `/etat-des-donnees/`.
14. **Accueil trop long** : « Aussi en ce moment » aligne des réunions de
    commission peu parlantes, et le chiffre « Positions de vote » est obscur.
    → Limiter la liste à 5 éléments, renommer ou expliquer le chiffre.
15. **Pas de recherche globale** : pour trouver un élu ou une loi, il faut
    d'abord savoir dans quelle rubrique chercher. → Un champ de recherche
    dans l'en-tête. Le plus gros chantier, à garder pour la fin.
