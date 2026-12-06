from rest_framework import viewsets

from .models import EtapeLoi, Loi, Scrutin, Thematique
from .serializers import EtapeLoiSerializer, LoiSerializer, ScrutinSerializer, ThematiqueSerializer


class ThematiqueViewSet(viewsets.ReadOnlyModelViewSet):
    """API publique en lecture seule listant les thématiques de loi."""

    queryset = Thematique.objects.all()
    serializer_class = ThematiqueSerializer


class LoiViewSet(viewsets.ReadOnlyModelViewSet):
    """API publique en lecture seule listant les dossiers législatifs (lois)."""

    queryset = Loi.objects.all()
    serializer_class = LoiSerializer


class ScrutinViewSet(viewsets.ReadOnlyModelViewSet):
    """API publique en lecture seule listant les scrutins."""

    queryset = Scrutin.objects.all()
    serializer_class = ScrutinSerializer
    filtres = {"loi": ("loi_id", int), "chambre": ("chambre", str)}


class EtapeLoiViewSet(viewsets.ReadOnlyModelViewSet):
    """
    API publique en lecture seule listant les étapes des dossiers législatifs.
    `?loi=<id>` restreint aux étapes d'une loi : sans ce filtre, la liste
    mélange les étapes de toutes les lois.
    """

    queryset = EtapeLoi.objects.all()
    serializer_class = EtapeLoiSerializer
    filtres = {"loi": ("loi_id", int)}
