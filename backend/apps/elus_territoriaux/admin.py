from django.contrib import admin

from .models import CollectiviteTerritoriale, CommuneReferentiel, EluTerritorial


@admin.register(EluTerritorial)
class EluTerritorialAdmin(admin.ModelAdmin):
    list_display = ("nom", "prenom", "echelon", "fonction", "departement_nom", "commune_nom", "collectivite")
    list_filter = ("echelon", "fonction_executive")
    search_fields = ("nom", "prenom", "identifiant_source", "commune_nom", "epci_nom")
    raw_id_fields = ("elu",)


@admin.register(CommuneReferentiel)
class CommuneReferentielAdmin(admin.ModelAdmin):
    list_display = ("commune_code", "departement_code", "region_code", "canton_code")
    search_fields = ("commune_code", "canton_code")
    list_filter = ("departement_code",)


@admin.register(CollectiviteTerritoriale)
class CollectiviteTerritorialeAdmin(admin.ModelAdmin):
    list_display = ("nom", "echelon", "telephone", "email", "site_web")
    list_filter = ("echelon",)
    search_fields = ("nom", "code_insee_commune", "siren")
