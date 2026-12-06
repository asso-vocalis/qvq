from rest_framework.routers import DefaultRouter

from .views import CirconscriptionViewSet

# Enregistré à la racine du routeur : combiné au path("api/circonscriptions/", ...)
# de config/urls.py, ça donne le préfixe /api/circonscriptions/ attendu.
router = DefaultRouter()
router.register("", CirconscriptionViewSet, basename="circonscription")

urlpatterns = router.urls
