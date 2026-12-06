from rest_framework import serializers

from .models import Elu


class EluSerializer(serializers.ModelSerializer):
    class Meta:
        model = Elu
        fields = "__all__"
