"""
Briques communes des pages de liste (élus, partis) : tri par en-têtes de
colonnes (_entetes_triables.html) et pied de liste (_pied_liste.html :
total, pagination numérotée, nombre d'éléments par page).
"""
from django.db.models.functions import Lower

from config.recherche import SansAccent

PAR_PAGE_CHOIX = (20, 50, 100)
PAR_PAGE_DEFAUT = 50


def alpha(champ):
    """Ordre alphabétique sans accent ni casse : « Éblé » à E, « de Rugy » à D."""
    return Lower(SansAccent(champ))


def colonnes_triables(libelles, tri, ordre, decroissantes=(), fixes=()):
    """
    En-têtes de `libelles` (clé d'URL → libellé) pour _entetes_triables.html.
    Premier clic : de A à Z, sauf pour les colonnes `decroissantes` (une
    date part du plus récent) ; sur la colonne déjà triée, l'ordre inverse.
    Les colonnes `fixes` ne se trient pas : simple étiquette.
    """
    colonnes = []
    for cle, libelle in libelles.items():
        if cle == tri:
            suivant = "asc" if ordre == "desc" else "desc"
        else:
            suivant = "desc" if cle in decroissantes else "asc"
        colonnes.append({
            "cle": cle,
            "libelle": libelle,
            "aria_sort": ("descending" if ordre == "desc" else "ascending") if cle == tri else "",
            "ordre_suivant": suivant,
            "ordre_suivant_libelle": "décroissant" if suivant == "desc" else "croissant",
            "fixe": cle in fixes,
        })
    return colonnes


class ListePagineeMixin:
    """
    Pagination d'une ListView au standard du site, pour _pied_liste.html.
    `unites` nomme les éléments (singulier, pluriel) ; `parametres_liste`
    liste les paramètres d'URL que le formulaire du nombre par page reporte ;
    `cible` est le bloc que htmx remplace.
    """

    unites = ("élément", "éléments")
    parametres_liste = ()
    cible = ""

    def get_paginate_by(self, queryset):
        par_page = self.request.GET.get("par_page", "")
        return int(par_page) if par_page in {str(n) for n in PAR_PAGE_CHOIX} else PAR_PAGE_DEFAUT

    def _fragment_demande(self):
        # Restauration d'historique htmx : elle attend la page entière.
        entetes = self.request.headers
        return bool(entetes.get("HX-Request")) and not entetes.get("HX-History-Restore-Request")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        page_obj = context["page_obj"]
        if context["is_paginated"]:
            context["pages"] = page_obj.paginator.get_elided_page_range(
                page_obj.number, on_each_side=1, on_ends=1
            )
        nombre = page_obj.paginator.count
        context["unites"], context["cible"] = self.unites, self.cible
        context["par_page"] = self.get_paginate_by(None)
        context["par_page_choix"] = PAR_PAGE_CHOIX
        context["caches_par_page"] = [
            (cle, valeur) for cle in self.parametres_liste
            if cle != "par_page" and (valeur := self.request.GET.get(cle, ""))
        ]
        context["htmx"] = self._fragment_demande()
        context["annonce"] = f"{nombre} {self.unites[nombre > 1]}" + (
            f", page {page_obj.number} sur {page_obj.paginator.num_pages}" if context["is_paginated"] else ""
        )
        # Pagination : le focus suit sur le titre des résultats, le lien
        # cliqué ayant disparu. Formulaires, onglets et en-têtes de tri
        # (requêtes avec HX-Trigger, leur id) le gardent : htmx le rend à
        # l'élément de même id.
        context["focus_resultats"] = context["htmx"] and not self.request.headers.get("HX-Trigger")
        return context
