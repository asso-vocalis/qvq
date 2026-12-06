from rest_framework import serializers

from .models import CollectiviteTerritoriale, CommuneReferentiel, EluTerritorial


class EluTerritorialSerializer(serializers.ModelSerializer):
    class Meta:
        model = EluTerritorial
        # Rapprochement calculé par le site, pas une donnée du RNE.
        exclude = ("elu",)


class CommuneReferentielSerializer(serializers.ModelSerializer):
    class Meta:
        model = CommuneReferentiel
        fields = "__all__"


class CollectiviteTerritorialeSerializer(serializers.ModelSerializer):
    class Meta:
        model = CollectiviteTerritoriale
        fields = "__all__"
