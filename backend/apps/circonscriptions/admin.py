from django.contrib import admin

from .models import Circonscription, PaysFrancaisEtranger, TerritoireSenatorial


@admin.register(Circonscription)
class CirconscriptionAdmin(admin.ModelAdmin):
    list_display = ("code", "departement_nom", "numero")
    list_filter = ("departement_nom",)
    search_fields = ("code", "departement_nom")


@admin.register(TerritoireSenatorial)
class TerritoireSenatorialAdmin(admin.ModelAdmin):
    list_display = ("departement_nom", "circonscription")


@admin.register(PaysFrancaisEtranger)
class PaysFrancaisEtrangerAdmin(admin.ModelAdmin):
    list_display = ("nom", "circonscription")
    list_filter = ("circonscription",)
    search_fields = ("nom",)
