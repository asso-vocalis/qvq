from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db import models
from django.db.models.functions import Upper
from django.utils.text import slugify

from config.recherche import SansAccent

ECHELON_COMMUNE = "COMMUNE"
ECHELON_EPCI = "EPCI"
ECHELON_DEPARTEMENT = "DEPARTEMENT"
ECHELON_REGION = "REGION"
ECHELON_CHOICES = [
    (ECHELON_COMMUNE, "Commune"),
    (ECHELON_EPCI, "Intercommunalité (EPCI)"),
    (ECHELON_DEPARTEMENT, "Département"),
    (ECHELON_REGION, "Région"),
]


class EluTerritorial(models.Model):
    """
    Un élu local (maire, conseiller municipal, communautaire, départemental,
    régional) du Répertoire national des élus. Séparé d'Elu : mandat attaché
    à une collectivité, autre source, et pas de votes. Le RNE ne donne ni
    identifiant stable, ni date de fin de mandat, ni étiquette politique.
    """

    echelon = models.CharField(max_length=11, choices=ECHELON_CHOICES)
    nom = models.CharField(max_length=150)
    prenom = models.CharField(max_length=150)

    # Entre dans la clé de rapprochement ; nullable pour ne pas faire échouer
    # l'import d'une ligne sans date.
    date_naissance = models.DateField(null=True, blank=True)

    # La commune (échelon COMMUNE) ou la commune représentée dans l'EPCI.
    commune_code = models.CharField(max_length=10, blank=True)
    commune_nom = models.CharField(max_length=200, blank=True)

    # Collectivité à statut particulier (Paris, Lyon, Marseille, Corse).
    code_collectivite_statut_particulier = models.CharField(max_length=10, blank=True)
    libelle_collectivite_statut_particulier = models.CharField(max_length=200, blank=True)

    # Texte : un SIREN peut commencer par des zéros.
    epci_siren = models.CharField(max_length=9, blank=True)
    epci_nom = models.CharField(max_length=200, blank=True)

    # Les conseillers départementaux sont élus par canton.
    canton_code = models.CharField(max_length=10, blank=True)
    canton_nom = models.CharField(max_length=200, blank=True)

    # Vide pour REGION, dont la source code les départements autrement.
    departement_code = models.CharField(max_length=3, blank=True)
    departement_nom = models.CharField(max_length=100, blank=True)

    # Section départementale d'un conseiller régional, à un autre format que
    # departement_code (« 1 » pour l'Ain) : surtout ne pas les mélanger.
    region_code = models.CharField(max_length=3, blank=True)
    region_nom = models.CharField(max_length=100, blank=True)
    section_departementale_code = models.CharField(max_length=5, blank=True)
    section_departementale_nom = models.CharField(max_length=100, blank=True)

    # Texte de la source tel quel (« 1er adjoint »), vide pour un simple
    # conseiller : jamais remplacé par une valeur par défaut.
    fonction = models.CharField(max_length=100, blank=True)
    # Fonction non vide, calculée à l'import pour ne pas relire le texte à
    # chaque filtre.
    fonction_executive = models.BooleanField(default=False)
    date_debut_fonction = models.DateField(null=True, blank=True)
    date_debut_mandat = models.DateField(null=True, blank=True)

    # Clé synthétique (sha1) : le RNE ne donne aucun identifiant stable. Deux
    # homonymes stricts de la même collectivité seraient fusionnés.
    identifiant_source = models.CharField(max_length=40, unique=True)

    # Date du dernier import où l'élu figurait : le RNE ne publie pas de fin de
    # mandat, rien n'est supprimé.
    derniere_vue_le = models.DateField()

    # Collectivité de l'élu, pour son contact ; renseignée par une tâche à part
    # (rattacher_elus_territoriaux_a_leur_collectivite), null si l'annuaire ne
    # la couvre pas.
    collectivite = models.ForeignKey(
        "CollectiviteTerritoriale",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="elus",
    )

    # Parlementaire en mandat qui est aussi cet élu local (cumul). Rempli par
    # une tâche à part (rattacher_elus_territoriaux_aux_parlementaires), pour
    # les seules lignes du dernier import ; null pour presque tous. Index
    # partiel (Meta) plutôt que sur toute la table.
    elu = models.ForeignKey(
        "elus.Elu",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="mandats_locaux",
        db_index=False,
    )

    # Prénom-nom suffixé par la clé, déjà unique : aucune requête par ligne sur
    # une table de cette taille. Jamais recalculé : une URL publiée ne change pas.
    slug = models.SlugField(max_length=200, unique=True, blank=True)

    class Meta:
        ordering = ["echelon", "departement_nom", "nom", "prenom"]
        # Filtres de la résolution d'un point et des fiches de territoire.
        indexes = [
            models.Index(fields=["echelon", "commune_code"], name="eluterr_echelon_commune_idx"),
            models.Index(fields=["echelon", "epci_siren"], name="eluterr_echelon_epci_idx"),
            models.Index(
                fields=["echelon", "departement_code"], name="eluterr_echelon_dept_idx"
            ),
            models.Index(fields=["echelon", "region_code"], name="eluterr_echelon_region_idx"),
            models.Index(
                fields=["elu"], name="eluterr_elu_idx", condition=models.Q(elu__isnull=False)
            ),
            # Recherche par nom, prénom et commune (voir config/recherche.py). Pas
            # sur les autres lieux, déjà rapides : chaque index alourdit l'import.
            GinIndex(OpClass(Upper(SansAccent("nom")), name="gin_trgm_ops"), name="eluterr_nom_trgm"),
            GinIndex(OpClass(Upper(SansAccent("prenom")), name="gin_trgm_ops"), name="eluterr_prenom_trgm"),
            GinIndex(
                OpClass(Upper(SansAccent("commune_nom")), name="gin_trgm_ops"), name="eluterr_commune_nom_trgm"
            ),
        ]
        verbose_name = "Élu territorial"
        verbose_name_plural = "Élus territoriaux"

    def __str__(self) -> str:
        return f"{self.prenom} {self.nom} ({self.get_echelon_display()})"

    @property
    def lieu(self):
        """Territoire du mandat, tel qu'affiché."""
        return {
            ECHELON_COMMUNE: self.commune_nom,
            ECHELON_EPCI: self.epci_nom,
            ECHELON_DEPARTEMENT: self.departement_nom,
            ECHELON_REGION: self.region_nom,
        }[self.echelon]

    def save(self, *args, **kwargs):
        # Hors import (admin, shell) : l'import fournit toujours le slug.
        if not self.slug:
            self.slug = f"{slugify(f'{self.prenom}-{self.nom}')}-{self.identifiant_source[:10]}"
        super().save(*args, **kwargs)


class CommuneReferentiel(models.Model):
    """
    Correspondance commune → canton, département, région (COG de l'INSEE) :
    le RNE ne donne que le canton de l'élu, ce référentiel permet de partir
    d'une adresse.
    """

    commune_code = models.CharField(max_length=10, unique=True)
    departement_code = models.CharField(max_length=3)
    # Même format que EluTerritorial.region_code : rapprochement par code.
    region_code = models.CharField(max_length=3)
    # Même format que EluTerritorial.canton_code ; un pseudo-canton couvre une
    # commune à cheval sur plusieurs cantons.
    canton_code = models.CharField(max_length=10)

    class Meta:
        ordering = ["commune_code"]
        verbose_name = "Référentiel commune"
        verbose_name_plural = "Référentiels commune"

    def __str__(self) -> str:
        return self.commune_code


class CollectiviteTerritoriale(models.Model):
    """
    Contact d'une collectivité (mairie, EPCI, conseils départemental et
    régional) selon l'annuaire de l'administration (DILA), partagé par tous
    ses élus. Contact de l'institution, jamais personnel ; couverture plus
    faible pour les départements et régions.
    """

    echelon = models.CharField(max_length=11, choices=ECHELON_CHOICES)
    nom = models.CharField(max_length=200)

    # La commune elle-même, ou la commune siège pour EPCI, département et
    # région : la DILA ne donne pas leur code, résolu via CommuneReferentiel.
    code_insee_commune = models.CharField(max_length=10, blank=True)
    # Clé de rapprochement des EPCI. Large : la source y met parfois autre
    # chose qu'un SIREN à 9 chiffres pour une mairie.
    siren = models.CharField(max_length=14, blank=True)

    adresse_ligne = models.CharField(max_length=255, blank=True)
    adresse_code_postal = models.CharField(max_length=10, blank=True)
    adresse_commune = models.CharField(max_length=200, blank=True)
    telephone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    site_web = models.URLField(blank=True)

    identifiant_dila = models.CharField(max_length=40, unique=True)

    # Comme EluTerritorial.derniere_vue_le.
    derniere_vue_le = models.DateField()

    class Meta:
        ordering = ["echelon", "nom"]
        verbose_name = "Collectivité territoriale"
        verbose_name_plural = "Collectivités territoriales"

    def __str__(self) -> str:
        return self.nom
