"""Filtres d'affichage des gabarits du site."""
import re

from django import template
from django.utils.html import format_html

register = template.Library()

_RE_CIRCONSCRIPTION = re.compile(r"^(.*\()(\d+)(?:e|re)( circonscription\))$")


@register.filter
def circonscription(libelle):
    """
    « Ariège (2e circonscription) » avec l'ordinal en exposant, « 1re » pour
    la première. Tout autre libellé est rendu tel quel.
    """
    correspondance = _RE_CIRCONSCRIPTION.match(libelle or "")
    if correspondance is None:
        return libelle
    debut, numero, fin = correspondance.groups()
    return format_html(
        "{}{}<sup>{}</sup>{}", debut, numero, "re" if numero == "1" else "e", fin
    )
