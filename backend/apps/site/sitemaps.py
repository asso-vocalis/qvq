"""
Plan du site (sitemap.xml) pour les moteurs de recherche.

Le site est rendu côté serveur avec des URL à base de slugs justement pour être
bien référencé (voir CLAUDE.md, « Front-end ») ; sans plan du site, un moteur ne
découvre une fiche d'élu, de loi ou de scrutin qu'en suivant les liens des
listes, paginées et filtrées : les fiches anciennes ou peu liées restent
introuvables.

Une section par type de fiche, réunies par un index (`/sitemap.xml`) : le
protocole plafonne un fichier à 50 000 URL (ici 10 000, voir `limit`) ; Django
découpe une section plus longue en pages (`?p=2`...).

Pas de `lastmod` : aucun modèle ne date sa dernière modification, et une date
inventée (date du scrutin, de l'import) ferait recrawler à tort ou jamais.
"""
from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from apps.elus.models import Elu
from apps.elus_territoriaux.models import EluTerritorial
from apps.partis.models import Parti
from apps.scrutins.models import Loi, Scrutin


class PagesPrincipalesSitemap(Sitemap):
    """Accueil et listes : les points d'entrée, sans leurs variantes filtrées."""

    def items(self):
        return [
            "site:accueil",
            "site:elu-liste",
            "site:parti-liste",
            "site:loi-liste",
            "site:scrutin-liste",
            "site:recherche-circonscription",
            "site:mentions-legales",
            "site:comprendre",
            "site:accessibilite",
            "site:plan-du-site",
        ]

    def location(self, nom):
        return reverse(nom)


class FichesSitemap(Sitemap):
    """
    Fiches d'un modèle, désignées par leur slug. Lecture des seuls slugs, triés
    par id : un ordre stable d'une page du plan à l'autre (sinon une fiche peut
    passer d'une page à l'autre entre deux lectures du robot), sur un index.
    """

    modele = None
    nom_url = None
    # Fichiers de 10 000 URL plutôt que les 50 000 permis : le rendu du gabarit
    # XML, proportionnel au nombre d'URL, prenait plus d'une seconde par
    # fichier et bloquait d'autant un worker gunicorn ; quelques fichiers de
    # plus dans l'index ne coûtent rien au robot.
    limit = 10000

    def items(self):
        return self.modele.objects.order_by("id").values_list("slug", flat=True)

    def location(self, slug):
        # Un seul reverse() par section, pas un par fiche : sur des dizaines de
        # milliers d'URL, la résolution répétée pèse plus que la requête SQL.
        if not hasattr(self, "_modele_url"):
            self._modele_url = reverse(self.nom_url, args=["SLUG"]).replace("SLUG", "{}")
        return self._modele_url.format(slug)


class ElusSitemap(FichesSitemap):
    modele = Elu
    nom_url = "site:elu-detail"


class PartisSitemap(FichesSitemap):
    modele = Parti
    nom_url = "site:parti-detail"


class LoisSitemap(FichesSitemap):
    modele = Loi
    nom_url = "site:loi-detail"


class ScrutinsSitemap(FichesSitemap):
    modele = Scrutin
    nom_url = "site:scrutin-detail"


class ElusTerritoriauxSitemap(FichesSitemap):
    modele = EluTerritorial
    nom_url = "site:elu-territorial-detail"


SITEMAPS = {
    "pages": PagesPrincipalesSitemap,
    "elus": ElusSitemap,
    "partis": PartisSitemap,
    "lois": LoisSitemap,
    "scrutins": ScrutinsSitemap,
    "elus-territoriaux": ElusTerritoriauxSitemap,
}
