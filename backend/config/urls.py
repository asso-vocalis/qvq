"""URLs racine : front-end public, admin, API des 4 apps métier, doc OpenAPI."""

from django.conf import settings
from django.contrib import admin
from django.contrib.sitemaps import views as sitemaps_views
from django.urls import include, path
from two_factor.admin import AdminSiteOTPRequired
from two_factor.urls import urlpatterns as tf_urls
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)

from apps.site.sitemaps import SITEMAPS
from apps.site.views import robots_txt

admin.site.__class__ = AdminSiteOTPRequired

urlpatterns = [
    # Front-end public (templates server-rendered), monté à la racine : voir
    # apps.site pour le détail des pages.
    path(settings.TWO_FACTOR_URL, include(tf_urls)),
    path(settings.ADMIN_URL, admin.site.urls),
    path("", include("apps.site.urls")),
    # Référencement : à la racine, là où les moteurs les cherchent (voir
    # apps/site/sitemaps.py et robots_txt).
    path("robots.txt", robots_txt, name="robots"),
    path("sitemap.xml", sitemaps_views.index, {"sitemaps": SITEMAPS}, name="sitemap"),
    path(
        "sitemap-<section>.xml",
        sitemaps_views.sitemap,
        {"sitemaps": SITEMAPS},
        name="django.contrib.sitemaps.views.sitemap",
    ),
    path("api/elus/", include("apps.elus.urls")),
    path("api/partis/", include("apps.partis.urls")),
    path("api/scrutins/", include("apps.scrutins.urls")),
    path("api/votes/", include("apps.votes.urls")),
    path("api/circonscriptions/", include("apps.circonscriptions.urls")),
    path("api/elus-territoriaux/", include("apps.elus_territoriaux.urls")),
    # Schéma OpenAPI brut (JSON/YAML), consommé par les deux vues de doc ci-dessous.
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    # UI interactive demandée par le brief : point d'entrée principal de la doc API.
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    # Redoc en plus de Swagger : lecture plus confortable pour une doc publique
    # consultée sans forcément vouloir exécuter des requêtes.
    # Gabarit dérivé : celui de drf-spectacular charge Google Fonts.
    path(
        "api/redoc/",
        SpectacularRedocView.as_view(url_name="schema", template_name="site/api_redoc.html"),
        name="redoc",
    ),
]
