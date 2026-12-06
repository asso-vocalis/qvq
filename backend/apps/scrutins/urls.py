from rest_framework.routers import DefaultRouter

from .views import EtapeLoiViewSet, LoiViewSet, ScrutinViewSet, ThematiqueViewSet

# "lois" -> /api/scrutins/lois/, "etapes" -> /api/scrutins/etapes/,
# "thematiques" -> /api/scrutins/thematiques/ ;
# racine du routeur -> /api/scrutins/ (les Scrutin eux-mêmes), même pattern
# que apps.partis (appartenances avant "").
router = DefaultRouter()
router.register("lois", LoiViewSet, basename="loi")
router.register("etapes", EtapeLoiViewSet, basename="etape-loi")
router.register("thematiques", ThematiqueViewSet, basename="thematique")
router.register("", ScrutinViewSet, basename="scrutin")

urlpatterns = router.urls
