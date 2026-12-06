from django.contrib.gis.db import models as gis_models
from django.contrib.postgres.fields import ArrayField
from django.db import models


class TerritoireAdmin(models.Model):
    """
    Base des quatre échelons administratifs de la carte (région, département,
    EPCI, commune) : un code INSEE, un nom, un contour (ADMIN EXPRESS),
    indépendants du découpage électoral des circonscriptions.
    """

    code = models.CharField(max_length=10, unique=True)
    nom = models.CharField(max_length=200)
    geometrie = gis_models.MultiPolygonField(srid=4326)

    # Parti en tête parmi les parlementaires du territoire, dénormalisé
    # (recalculer_cartes_politiques) : trop coûteux à calculer à chaque
    # affichage de la carte.
    parti_code = models.CharField(max_length=20, blank=True)
    parti_couleur = models.CharField(max_length=7, blank=True)
    parti_sieges = models.PositiveSmallIntegerField(null=True, blank=True)
    sieges_total = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        abstract = True
        ordering = ["nom"]

    def __str__(self) -> str:
        return self.nom


class TerritoireAvecSieges(TerritoireAdmin):
    """
    Échelons dont les sièges se partitionnent (régions, départements) : les
    seuls dont on peut additionner les sièges sans compter un élu deux fois.
    """

    # Sièges de chaque parti, par chambre (`{sigle: {"AN": n, "SENAT": n}}`),
    # pour la légende de la carte, y compris là où le parti n'est pas en tête.
    sieges_par_parti = models.JSONField(default=dict, blank=True)

    class Meta(TerritoireAdmin.Meta):
        abstract = True


class Region(TerritoireAvecSieges):
    """Région ou collectivité assimilée : échelon par défaut de la carte."""


class DepartementManager(models.Manager):
    def noms_parlementaires(self, codes_departement):
        """
        `{code département: {Elu.departement_nom}}`, déduits des
        circonscriptions de ses communes : Etalab et l'AN ne codent pas
        l'outre-mer de la même façon, une jointure par code ne trouverait aucun
        élu ultramarin. Saint-Barthélemy et Saint-Martin ajoutent leur
        territoire sénatorial.
        """
        from apps.circonscriptions.models import Circonscription

        codes_par_departement = Commune.objects.circonscriptions_par_departement(
            codes_departement
        )
        circonscriptions = {
            circonscription.code: circonscription
            for circonscription in Circonscription.objects.filter(
                code__in=set().union(*codes_par_departement.values())
            ).prefetch_related("territoires_senatoriaux")
        }
        noms = {}
        for code_departement, codes in codes_par_departement.items():
            noms[code_departement] = set()
            for code in codes:
                circonscription = circonscriptions.get(code)
                if circonscription is None:
                    continue
                noms[code_departement].add(circonscription.departement_nom)
                if circonscription.territoires_senatoriaux.all():
                    for commune in Commune.objects.filter(
                        departement_code=code_departement, circonscription_codes__contains=[code]
                    ).only("geometrie"):
                        noms[code_departement].add(
                            circonscription.territoire_senatorial(
                                commune.geometrie.point_on_surface
                            )
                        )
        return noms


class Departement(TerritoireAvecSieges):
    """Département ou collectivité assimilée."""

    region_code = models.CharField(max_length=3)

    objects = DepartementManager()


class Epci(TerritoireAdmin):
    """Intercommunalité (EPCI), identifiée par son SIREN."""


class CommuneManager(models.Manager):
    def circonscriptions_par_departement(self, codes_departement):
        """`{code_département: {codes de circonscription}}`, d'après les
        circonscriptions de ses communes (voir `circonscription_codes`)."""
        par_departement = {code: set() for code in codes_departement}
        for code_departement, codes in self.filter(
            departement_code__in=codes_departement
        ).values_list("departement_code", "circonscription_codes"):
            par_departement[code_departement].update(codes)
        return par_departement


class Commune(TerritoireAdmin):
    """
    Commune, échelon le plus fin de la carte ; distincte de
    CommuneReferentiel, qui sert au rapprochement avec les élus.
    """

    # Échelons englobants, stockés pour éviter une requête spatiale.
    departement_code = models.CharField(max_length=3)
    region_code = models.CharField(max_length=3)
    epci_code = models.CharField(max_length=10)

    # Circonscriptions de la commune, d'après les bureaux de vote (les contours
    # simplifiés en trouveraient de trop), calculées à l'import. Une liste : une
    # grande ville en a plusieurs.
    circonscription_codes = ArrayField(
        models.CharField(max_length=6), default=list, blank=True
    )

    objects = CommuneManager()
