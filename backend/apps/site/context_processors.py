def url_canonique(request):
    """
    URL canonique de la page, pour le `<link rel="canonical">` de base.html.

    Une même liste existe sous d'innombrables variantes de paramètres (filtres,
    recherche, ordre des paramètres, fragments htmx boostés) : sans canonique,
    un moteur les indexe comme autant de pages en double et dilue leur poids.
    La canonique garde le seul chemin, plus le numéro de page au-delà de la
    première : chaque page d'une liste montre d'autres fiches, la ramener à la
    page 1 ferait ignorer celles qu'elle seule contient.
    """
    page = request.GET.get("page", "")
    suffixe = f"?page={page}" if page.isascii() and page.isdigit() and int(page) > 1 else ""
    return {"url_canonique": request.build_absolute_uri(request.path) + suffixe}
