"""
Vues du site public, une par module thématique (voir chacun). Ce paquet
réexporte les vues utilisées par les routes (apps/site/urls.py,
config/urls.py) : les routes écrivent toujours `views.AccueilView`.
"""
from .accueil import AccueilView
from .carte import ContoursTerritoiresView, TerritoireElusView, TerritoiresLegendeView
from .etat_donnees import etat_donnees
from .elus import EluDetailView, EluListView, EluTerritorialDetailView, collaborateurs_elu, photo_elu
from .lois import LoiDetailView, LoiListView
from .partis import PartiDetailView, PartiListView, logo_parti
from .recherche import (
    RechercheCirconscriptionView,
    RechercheParPaysView,
    RechercheParPointView,
    RechercheTerritoireView,
)
from .referencement import robots_txt
from .scrutins import ScrutinDetailView, ScrutinListView

__all__ = [
    "AccueilView",
    "ContoursTerritoiresView",
    "EluDetailView",
    "EluListView",
    "EluTerritorialDetailView",
    "LoiDetailView",
    "LoiListView",
    "PartiDetailView",
    "PartiListView",
    "RechercheCirconscriptionView",
    "RechercheParPaysView",
    "RechercheParPointView",
    "RechercheTerritoireView",
    "ScrutinDetailView",
    "ScrutinListView",
    "TerritoireElusView",
    "TerritoiresLegendeView",
    "collaborateurs_elu",
    "etat_donnees",
    "logo_parti",
    "photo_elu",
    "robots_txt",
]
