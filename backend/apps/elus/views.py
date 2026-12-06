from rest_framework import viewsets

from .models import Elu
from .serializers import EluSerializer


class EluViewSet(viewsets.ReadOnlyModelViewSet):
    """API publique en lecture seule listant les élus (députés et sénateurs)."""

    queryset = Elu.objects.all()
    serializer_class = EluSerializer
    filtres = {"chambre": ("chambre", str), "mandat_en_cours": ("mandat_en_cours", bool)}
