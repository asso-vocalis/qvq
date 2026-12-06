from django.contrib import admin

from .models import Vote


@admin.register(Vote)
class VoteAdmin(admin.ModelAdmin):
    list_display = ("elu", "scrutin", "position", "absence_deduite")
    list_filter = ("position", "absence_deduite")
    autocomplete_fields = ("elu", "scrutin")
