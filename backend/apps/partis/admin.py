import hashlib

from django import forms
from django.contrib import admin

from .models import AppartenancePartis, LogoParti, Parti

TAILLE_MAX_LOGO = 500 * 1024
# Formats acceptés, reconnus à leurs premiers octets plutôt qu'au nom ou au
# type annoncés par le navigateur. Pas de SVG : il peut porter du script.
SIGNATURES_LOGO = {
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
}


def type_mime_logo(contenu):
    """Type MIME du logo d'après ses premiers octets, ou None si le format n'est pas accepté."""
    if contenu[:4] == b"RIFF" and contenu[8:12] == b"WEBP":
        return "image/webp"
    return next((mime for signature, mime in SIGNATURES_LOGO.items() if contenu.startswith(signature)), None)


class PartiAdminForm(forms.ModelForm):
    """Fiche d'un parti dans l'admin, avec le dépôt de son logo (stocké à part, LogoParti)."""

    logo_fichier = forms.FileField(
        label="Logo", required=False,
        help_text="PNG, JPEG ou WebP, 500 Ko au plus. Remplace le logo actuel.",
    )
    supprimer_logo = forms.BooleanField(label="Supprimer le logo actuel", required=False)

    class Meta:
        model = Parti
        fields = "__all__"

    def clean_logo_fichier(self):
        fichier = self.cleaned_data.get("logo_fichier")
        if not fichier:
            return None
        if fichier.size > TAILLE_MAX_LOGO:
            raise forms.ValidationError("Le logo dépasse 500 Ko.")
        contenu = fichier.read()
        type_mime = type_mime_logo(contenu)
        if type_mime is None:
            raise forms.ValidationError("Format non accepté : PNG, JPEG ou WebP seulement.")
        return contenu, type_mime


@admin.register(Parti)
class PartiAdmin(admin.ModelAdmin):
    form = PartiAdminForm
    list_display = ("sigle", "nom", "couleur", "position_politique")
    # Éditable directement depuis la liste : c'est le seul endroit où ce
    # classement gauche-droite est renseigné (aucune source open data).
    list_editable = ("position_politique",)
    search_fields = ("sigle", "nom")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        logo = form.cleaned_data.get("logo_fichier")
        if logo:
            contenu, type_mime = logo
            LogoParti.objects.update_or_create(
                parti=obj,
                defaults={
                    "contenu": contenu,
                    "type_mime": type_mime,
                    "empreinte": hashlib.sha256(contenu).hexdigest(),
                },
            )
        elif form.cleaned_data.get("supprimer_logo"):
            LogoParti.objects.filter(parti=obj).delete()


@admin.register(AppartenancePartis)
class AppartenancePartisAdmin(admin.ModelAdmin):
    list_display = ("elu", "parti", "date_debut", "date_fin")
    list_filter = ("parti",)
    autocomplete_fields = ("elu", "parti")
