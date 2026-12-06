from rest_framework import viewsets

from .models import CollectiviteTerritoriale, CommuneReferentiel, EluTerritorial
from .serializers import (
    CollectiviteTerritorialeSerializer,
    CommuneReferentielSerializer,
    EluTerritorialSerializer,
)


class EluTerritorialViewSet(viewsets.ReadOnlyModelViewSet):
    """API publique en lecture seule listant les élus territoriaux (maires,
    conseillers municipaux/communautaires/départementaux/régionaux)."""

    queryset = EluTerritorial.objects.all()
    serializer_class = EluTerritorialSerializer
    filtres = {"echelon": ("echelon", str), "commune_code": ("commune_code", str)}


class CommuneReferentielViewSet(viewsets.ReadOnlyModelViewSet):
    """API publique en lecture seule du référentiel commune ->
    canton/département/région (voir CommuneReferentiel)."""

    queryset = CommuneReferentiel.objects.all()
    serializer_class = CommuneReferentielSerializer


class CollectiviteTerritorialeViewSet(viewsets.ReadOnlyModelViewSet):
    """API publique en lecture seule des coordonnées de contact des
    collectivités territoriales (voir CollectiviteTerritoriale)."""

    queryset = CollectiviteTerritoriale.objects.all()
    serializer_class = CollectiviteTerritorialeSerializer
