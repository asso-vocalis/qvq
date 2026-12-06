from rest_framework import serializers

from .models import Circonscription


class CirconscriptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Circonscription
        # `geometrie` exclu : pas de djangorestframework-gis (hors périmètre
        # v1, voir docs/architecture.md) — cette API sert la liste/le détail
        # texte des circonscriptions, pas leurs tracés.
        fields = ["id", "code", "departement_code", "departement_nom", "numero"]
