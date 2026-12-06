from rest_framework import viewsets

from .models import AppartenancePartis, Parti
from .serializers import AppartenancePartisSerializer, PartiSerializer


class PartiViewSet(viewsets.ReadOnlyModelViewSet):
    """API publique en lecture seule listant les partis/groupes politiques."""

    queryset = Parti.objects.all()
    serializer_class = PartiSerializer


class AppartenancePartisViewSet(viewsets.ReadOnlyModelViewSet):
    """API publique en lecture seule listant l'historique d'appartenance élu ↔ parti."""

    queryset = AppartenancePartis.objects.all()
    serializer_class = AppartenancePartisSerializer
    filtres = {"elu": ("elu_id", int), "parti": ("parti_id", int)}
