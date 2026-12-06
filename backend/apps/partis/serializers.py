from rest_framework import serializers

from .models import AppartenancePartis, Parti


class PartiSerializer(serializers.ModelSerializer):
    class Meta:
        model = Parti
        fields = "__all__"


class AppartenancePartisSerializer(serializers.ModelSerializer):
    class Meta:
        model = AppartenancePartis
        fields = "__all__"
