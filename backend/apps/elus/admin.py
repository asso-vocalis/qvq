from django.contrib import admin

from .models import Commission, Elu, GroupeParlementaire, MembreCommission, MembreGroupe, PhotoElu


class MembreCommissionInline(admin.TabularInline):
    model = MembreCommission
    extra = 0
    autocomplete_fields = ("commission",)


class MembreGroupeInline(admin.TabularInline):
    model = MembreGroupe
    extra = 0
    autocomplete_fields = ("groupe",)


@admin.register(Elu)
class EluAdmin(admin.ModelAdmin):
    list_display = ("nom", "prenom", "chambre", "circonscription", "identifiant_source")
    list_filter = ("chambre",)
    search_fields = ("nom", "prenom", "identifiant_source")
    inlines = (MembreCommissionInline, MembreGroupeInline)


@admin.register(Commission)
class CommissionAdmin(admin.ModelAdmin):
    list_display = ("libelle", "libelle_abrege", "chambre", "identifiant_source")
    list_filter = ("chambre",)
    search_fields = ("libelle", "libelle_abrege", "identifiant_source")


@admin.register(GroupeParlementaire)
class GroupeParlementaireAdmin(admin.ModelAdmin):
    list_display = ("libelle", "type", "identifiant_source")
    list_filter = ("type",)
    search_fields = ("libelle", "identifiant_source")


@admin.register(PhotoElu)
class PhotoEluAdmin(admin.ModelAdmin):
    # Les octets de l'image ne sont ni affichés ni modifiables ici : la copie
    # vient de l'import (importer_photos_elus).
    list_display = ("elu", "type_mime", "url_source", "mise_a_jour")
    fields = ("elu", "type_mime", "url_source", "empreinte", "mise_a_jour")
    readonly_fields = fields
    search_fields = ("elu__nom", "elu__prenom")

    def has_add_permission(self, request):
        return False
