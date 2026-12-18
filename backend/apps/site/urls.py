from django.conf import settings
from django.urls import path
from django.views.generic import TemplateView

from . import views

app_name = "site"

urlpatterns = [
    path("", views.AccueilView.as_view(), name="accueil"),
    path(
        "mentions-legales/",
        TemplateView.as_view(
            template_name="site/mentions_legales.html",
            extra_context={"editeur": settings.MENTIONS_LEGALES},
        ),
        name="mentions-legales",
    ),
    path("etat-des-donnees/", views.etat_donnees, name="etat-donnees"),
    path(
        "comprendre/",
        TemplateView.as_view(template_name="site/comprendre.html"),
        name="comprendre",
    ),
    path(
        "accessibilite/",
        TemplateView.as_view(
            template_name="site/accessibilite.html",
            extra_context={"editeur": settings.MENTIONS_LEGALES},
        ),
        name="accessibilite",
    ),
    path(
        "plan-du-site/",
        TemplateView.as_view(template_name="site/plan_du_site.html"),
        name="plan-du-site",
    ),
    path("elus/", views.EluListView.as_view(), name="elu-liste"),
    path("elus/<slug:slug>/", views.EluDetailView.as_view(), name="elu-detail"),
    path("elus/<slug:slug>/collaborateurs/", views.collaborateurs_elu, name="elu-collaborateurs"),
    path("elus/<slug:slug>/photo/", views.photo_elu, name="elu-photo"),
    path(
        "elus-territoriaux/<slug:slug>/",
        views.EluTerritorialDetailView.as_view(),
        name="elu-territorial-detail",
    ),
    path("partis/", views.PartiListView.as_view(), name="parti-liste"),
    path("partis/<slug:slug>/", views.PartiDetailView.as_view(), name="parti-detail"),
    path("partis/<slug:slug>/logo/", views.logo_parti, name="parti-logo"),
    path("lois/", views.LoiListView.as_view(), name="loi-liste"),
    path("lois/<slug:slug>/", views.LoiDetailView.as_view(), name="loi-detail"),
    path("scrutins/", views.ScrutinListView.as_view(), name="scrutin-liste"),
    path("scrutins/<slug:slug>/", views.ScrutinDetailView.as_view(), name="scrutin-detail"),
    path(
        "circonscriptions/",
        views.RechercheCirconscriptionView.as_view(),
        name="recherche-circonscription",
    ),
    path(
        "circonscriptions/recherche/",
        views.RechercheTerritoireView.as_view(),
        name="recherche-territoire",
    ),
    path(
        "circonscriptions/point/",
        views.RechercheParPointView.as_view(),
        name="recherche-circonscription-point",
    ),
    path(
        "circonscriptions/pays/",
        views.RechercheParPaysView.as_view(),
        name="recherche-circonscription-pays",
    ),
    path(
        "circonscriptions/territoire/",
        views.TerritoireElusView.as_view(),
        name="recherche-circonscription-territoire",
    ),
    path(
        "circonscriptions/contours/",
        views.ContoursTerritoiresView.as_view(),
        name="recherche-circonscription-contours",
    ),
    path(
        "circonscriptions/legende/",
        views.TerritoiresLegendeView.as_view(),
        name="recherche-circonscription-legende",
    ),
]
