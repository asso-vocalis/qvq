from django.contrib import admin

from .models import EtapeLoi, Loi, MotCle, RoleLoi, Scrutin, Thematique


class MotCleInline(admin.TabularInline):
    # Édition des mots-clés directement sur la page de la Thematique (plutôt
    # qu'une liste plate séparée) : c'est là qu'on veut les ajuster en
    # pratique — voir un thème et ses mots-clés d'un coup d'œil (choix
    # collectif du 2026-09-09, remplace le dict en dur REGLES_THEMATIQUES).
    model = MotCle
    extra = 1


@admin.register(Thematique)
class ThematiqueAdmin(admin.ModelAdmin):
    list_display = ("nom", "code", "ordre")
    search_fields = ("nom", "code")
    inlines = [MotCleInline]


class EtapeLoiInline(admin.TabularInline):
    # Lecture seule : les étapes sont intégralement réécrites par l'import
    # quotidien (voir apps.scrutins.tasks.importer_etapes_lois_depuis_source),
    # une correction manuelle serait écrasée le lendemain.
    model = EtapeLoi
    fields = ("date", "chambre", "phase", "libelle", "organe", "conclusion", "scrutin")
    readonly_fields = fields
    can_delete = False
    extra = 0

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Loi)
class LoiAdmin(admin.ModelAdmin):
    list_display = ("titre", "chambre", "statut", "identifiant_source")
    list_filter = ("chambre", "statut", "thematiques")
    inlines = [EtapeLoiInline]
    search_fields = ("titre", "identifiant_source", "identifiant_senat")
    filter_horizontal = ("thematiques",)


@admin.register(Scrutin)
class ScrutinAdmin(admin.ModelAdmin):
    list_display = ("titre", "chambre", "date_scrutin", "resultat", "loi", "identifiant_source")
    list_filter = ("chambre", "resultat", "type_scrutin")
    search_fields = ("titre", "identifiant_source")
    autocomplete_fields = ("loi",)


@admin.register(RoleLoi)
class RoleLoiAdmin(admin.ModelAdmin):
    list_display = ("elu", "role", "loi")
    list_filter = ("role",)
    search_fields = ("elu__nom", "elu__prenom", "loi__titre")
    autocomplete_fields = ("elu", "loi")
