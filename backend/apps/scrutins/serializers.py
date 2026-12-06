from rest_framework import serializers

from .models import EtapeLoi, Loi, Scrutin, Thematique


class ThematiqueSerializer(serializers.ModelSerializer):
    class Meta:
        model = Thematique
        fields = "__all__"


class LoiSerializer(serializers.ModelSerializer):
    class Meta:
        model = Loi
        fields = "__all__"


class ScrutinSerializer(serializers.ModelSerializer):
    class Meta:
        model = Scrutin
        fields = "__all__"


class EtapeLoiSerializer(serializers.ModelSerializer):
    class Meta:
        model = EtapeLoi
        fields = "__all__"
