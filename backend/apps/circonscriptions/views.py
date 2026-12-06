from rest_framework import viewsets

from .models import Circonscription
from .serializers import CirconscriptionSerializer


class CirconscriptionViewSet(viewsets.ReadOnlyModelViewSet):
    """API publique en lecture seule listant les circonscriptions législatives."""

    queryset = Circonscription.objects.all()
    serializer_class = CirconscriptionSerializer
