from rest_framework import viewsets

from .models import Vote
from .serializers import VoteSerializer


class VoteViewSet(viewsets.ReadOnlyModelViewSet):
    """API publique en lecture seule listant les positions de vote (élu × scrutin)."""

    queryset = Vote.objects.all()
    serializer_class = VoteSerializer
    filtres = {"elu": ("elu_id", int), "scrutin": ("scrutin_id", int)}
