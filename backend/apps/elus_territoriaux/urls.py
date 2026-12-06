from rest_framework.routers import DefaultRouter

from .views import CollectiviteTerritorialeViewSet, CommuneReferentielViewSet, EluTerritorialViewSet

# Enregistré à la racine du routeur : combiné au
# path("api/elus-territoriaux/", ...) de config/urls.py, ça donne le préfixe
# /api/elus-territoriaux/ attendu.
router = DefaultRouter()
router.register("", EluTerritorialViewSet, basename="elu-territorial")
# Sous-chemins dédiés pour les référentiels (pas des élus) : évite de les
# mélanger avec la liste des élus territoriaux sur le même préfixe racine.
router.register("communes-referentiel", CommuneReferentielViewSet, basename="commune-referentiel")
router.register(
    "collectivites-territoriales", CollectiviteTerritorialeViewSet, basename="collectivite-territoriale"
)

urlpatterns = router.urls
