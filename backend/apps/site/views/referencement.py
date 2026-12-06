"""Référencement : robots.txt (le plan du site est dans apps/site/sitemaps.py)."""
from django.http import HttpResponse
from django.urls import reverse


# Fragments htmx de la recherche par circonscription (carte, légende,
# résultats d'un clic) : sans intérêt hors de la page qui les appelle, et
# appelés avec des paramètres infinis (coordonnées, emprise de carte) qui
# gaspilleraient le temps d'exploration d'un robot.
FRAGMENTS_NON_INDEXES = [
    "site:recherche-territoire",
    "site:recherche-circonscription-point",
    "site:recherche-circonscription-pays",
    "site:recherche-circonscription-territoire",
    "site:recherche-circonscription-contours",
    "site:recherche-circonscription-legende",
]


def robots_txt(request):
    """
    robots.txt : tout le site est public et indexable, sauf l'admin, les
    fragments htmx et l'API (données JSON, pas des pages : ses innombrables
    pages de résultats noieraient les fiches). Pointe vers le plan du site.
    """
    lignes = ["User-agent: *", "Disallow: /admin/", "Disallow: /api/"]
    lignes += [f"Disallow: {reverse(nom)}" for nom in FRAGMENTS_NON_INDEXES]
    lignes.append(f"Sitemap: {request.build_absolute_uri(reverse('sitemap'))}")
    return HttpResponse("\n".join(lignes) + "\n", content_type="text/plain; charset=utf-8")
