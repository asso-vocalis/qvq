from rest_framework.routers import DefaultRouter

from .views import EluViewSet

# Enregistré à la racine du routeur : combiné au path("api/elus/", ...) de config/urls.py,
# ça donne le préfixe /api/elus/ demandé par le brief pour cette app.
router = DefaultRouter()
router.register("", EluViewSet, basename="elu")

urlpatterns = router.urls
