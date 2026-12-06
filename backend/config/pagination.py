from rest_framework.pagination import CursorPagination


class PaginationParCurseur(CursorPagination):
    """
    Pagination de toute l'API publique : par curseur plutôt que par numéro de page.

    Une page numérotée coûte un `COUNT(*)` sur toute la table à chaque requête,
    et un `OFFSET` qui fait lire puis jeter toutes les lignes précédentes : la
    dernière page de /api/votes/ prenait plus de 6 s. Le curseur
    (`WHERE id > <dernier id vu> ORDER BY id LIMIT n`) coûte le même prix à
    n'importe quelle profondeur. Contrepartie assumée : pas de `count` ni
    d'accès direct à la page N, on suit `next`/`previous`.

    Tri sur la clé primaire : seule colonne à la fois unique (un curseur sur une
    colonne non unique saute ou répète des lignes), indexée, et jamais modifiée
    après création — l'upsert en masse des imports garde l'`id` des lignes
    existantes et ajoute les nouvelles à la fin, donc un parcours en cours
    pendant un import ne perd rien. Le tri par défaut des modèles (`Meta.ordering`)
    ne s'applique donc pas à l'API.
    """

    ordering = "id"
    # Un client qui aspire toute une table (les votes) peut demander de plus
    # grandes pages pour faire moins de requêtes ; le plafond borne le coût
    # d'une seule réponse (sérialisation et mémoire du worker gunicorn).
    page_size_query_param = "page_size"
    max_page_size = 500
