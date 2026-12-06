"""
Recherche textuelle insensible aux accents, indexable.

Le lookup `__unaccent` de django.contrib.postgres appelle la fonction SQL
`unaccent()`, déclarée STABLE (son dictionnaire peut changer) : PostgreSQL
refuse un index sur une expression qui n'est pas IMMUTABLE. Chaque recherche
(`nom__unaccent__icontains`...) relisait donc toute la table : environ 0,4 s
sur les élus territoriaux, payées deux fois avec le COUNT de la pagination.

`qvq_unaccent()` (migration elus.0015_recherche_trigramme) enveloppe
`unaccent()` avec son dictionnaire désigné explicitement, ce qui la rend sûre
à déclarer IMMUTABLE ; le lookup `__sans_accent` l'appelle à la place, et les
index trigramme (`pg_trgm`, `gin_trgm_ops`) des champs recherchés portent sur
exactement l'expression qu'il produit pour `icontains` :
`UPPER(qvq_unaccent(champ))`. Une expression différente, même équivalente, et
PostgreSQL ignore l'index (voir les tests de apps/site/test_recherche.py).

Mêmes résultats que `__unaccent` : même fonction, même dictionnaire.
"""
from django.db.models import CharField, TextField, Transform


class SansAccent(Transform):
    lookup_name = "sans_accent"
    function = "qvq_unaccent"
    # Appliqué aussi au terme cherché : « Mélenchon » trouve « MELENCHON ».
    bilateral = True


CharField.register_lookup(SansAccent)
TextField.register_lookup(SansAccent)
