from rest_framework.routers import DefaultRouter

from .views import AppartenancePartisViewSet, PartiViewSet

# Racine du routeur -> /api/partis/ (les Parti eux-mêmes).
# "appartenances" -> /api/partis/appartenances/ (le second modèle de cette app).
router = DefaultRouter()
router.register("appartenances", AppartenancePartisViewSet, basename="appartenance-parti")
router.register("", PartiViewSet, basename="parti")

urlpatterns = router.urls
