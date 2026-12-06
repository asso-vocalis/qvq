import unicodedata

from django.contrib.gis.db import models as gis_models
from django.db import models


class CirconscriptionManager(models.Manager):
    def depuis_point(self, point):
        """Circonscription qui contient `point` (WGS84), ou None (étranger, mer)."""
        return self.filter(geometrie__contains=point).first()


class Circonscription(models.Model):
    """
    Circonscription d'un député : on résout un point en circonscription, puis
    en élus (Elu.departement_nom, numero_circonscription).
    """

    # Code de la source (« 69002 »), clé de rapprochement des imports.
    code = models.CharField(max_length=6, unique=True)
    departement_code = models.CharField(max_length=3)
    # Clé de rapprochement avec Elu.departement_nom : les mandats ne donnent
    # que le nom du département.
    departement_nom = models.CharField(max_length=100)
    numero = models.PositiveSmallIntegerField()
    # Null pour les circonscriptions des Français de l'étranger, sans contour :
    # résolues par pays (PaysFrancaisEtranger), jamais par la carte.
    geometrie = gis_models.MultiPolygonField(srid=4326, null=True, blank=True)

    # Parti du député, dénormalisé comme pour apps.territoires.
    parti_code = models.CharField(max_length=20, blank=True)
    parti_couleur = models.CharField(max_length=7, blank=True)
    parti_sieges = models.PositiveSmallIntegerField(null=True, blank=True)
    sieges_total = models.PositiveSmallIntegerField(null=True, blank=True)

    objects = CirconscriptionManager()

    class Meta:
        ordering = ["departement_nom", "numero"]
        verbose_name = "Circonscription"
        verbose_name_plural = "Circonscriptions"

    def __str__(self) -> str:
        return f"{self.departement_nom} ({self.numero}e circonscription)"

    def territoire_senatorial(self, point):
        """
        Nom du territoire dont les sénateurs représentent `point` : son
        TerritoireSenatorial s'il en a, sinon le département.
        """
        territoire = self.territoires_senatoriaux.filter(geometrie__contains=point).first()
        return territoire.departement_nom if territoire else self.departement_nom


class TerritoireSenatorial(models.Model):
    """
    Partie d'une circonscription qui élit ses sénateurs à part : seule la
    circonscription de Saint-Barthélemy et Saint-Martin en a besoin, chaque
    île ayant son sénateur.
    """

    circonscription = models.ForeignKey(
        Circonscription, on_delete=models.CASCADE, related_name="territoires_senatoriaux"
    )
    # Clé de rapprochement avec Elu.departement_nom des sénateurs.
    departement_nom = models.CharField(max_length=100)
    # Les territoires d'une circonscription la recouvrent entièrement.
    geometrie = gis_models.MultiPolygonField(srid=4326)

    class Meta:
        ordering = ["circonscription", "departement_nom"]
        constraints = [
            models.UniqueConstraint(
                fields=["circonscription", "departement_nom"],
                name="territoire_senatorial_unique_par_circonscription",
            )
        ]
        verbose_name = "Territoire sénatorial"
        verbose_name_plural = "Territoires sénatoriaux"

    def __str__(self) -> str:
        return f"{self.departement_nom} ({self.circonscription})"


def _cle_tri_pays(nom):
    """Tri alphabétique français approché, sans dépendre de la collation de
    la base : accents ignorés ("Égypte" entre "Danemark" et "Espagne"), et
    préfixe "Îles " ignoré ("Îles Marshall" à M)."""
    nom = nom.removeprefix("Îles ")
    sans_accents = unicodedata.normalize("NFD", nom).encode("ascii", "ignore").decode()
    return sans_accents.casefold()


class PaysFrancaisEtrangerManager(models.Manager):
    def noms_tries(self):
        """Noms des pays dans l'ordre du sélecteur de "Trouver mes élus"."""
        return sorted(self.values_list("nom", flat=True), key=_cle_tri_pays)


class PaysFrancaisEtranger(models.Model):
    """
    Pays de résidence d'un Français établi hors de France, rattaché à sa
    circonscription législative. Ces 11 circonscriptions n'ont aucun contour
    publié : "Trouver mes élus" les résout par un sélecteur de pays (voir
    apps.site.RechercheParPaysView), le pays seul déterminant la
    circonscription. Source : tableau n° 1 ter annexé au Code électoral,
    chargé par la migration circonscriptions.0004 (noms de pays actualisés
    et territoires absents du tableau : voir cette migration).

    Aucune tâche d'import : pas de source lisible par une machine (le
    tableau n'existe que dans le Code électoral), et il ne change qu'à un
    redécoupage voté par le Parlement. Une correction ponctuelle (ajout
    d'un pays) se fait dans l'admin. Un redécoupage passe par une nouvelle
    migration de données, versionnée : une modification faite seulement
    dans l'admin de production manquerait à toute base créée de zéro.
    """

    # Clé du sélecteur (valeur transmise par le formulaire) : unique.
    nom = models.CharField(max_length=100, unique=True)
    # limit_choices_to : l'admin ne propose que les 11 circonscriptions des
    # Français établis hors de France, pas les 566 autres.
    circonscription = models.ForeignKey(
        Circonscription,
        on_delete=models.PROTECT,
        related_name="pays_francais_etranger",
        limit_choices_to={"departement_code": "ZZ"},
    )

    objects = PaysFrancaisEtrangerManager()

    class Meta:
        ordering = ["nom"]
        verbose_name = "Pays (Français établis hors de France)"
        verbose_name_plural = "Pays (Français établis hors de France)"

    def __str__(self) -> str:
        return self.nom
