from django.db import models
from django.utils.text import slugify

# Partagé avec Scrutin.chambre : élus et scrutins ont le même référentiel.
CHAMBRE_CHOICES = [
    ("AN", "Assemblée nationale"),
    ("SENAT", "Sénat"),
    ("UE", "Parlement européen"),
]


class Elu(models.Model):
    """
    Député, sénateur ou eurodéputé : l'entité pivot du site, à laquelle se
    rattachent ses partis successifs (AppartenancePartis) et ses votes (Vote).
    """

    nom = models.CharField(max_length=150)
    prenom = models.CharField(max_length=150)
    chambre = models.CharField(max_length=5, choices=CHAMBRE_CHOICES)

    # Généré à la création (save()), jamais recalculé : un nom corrigé ne casse
    # pas un lien déjà partagé ou indexé.
    slug = models.SlugField(max_length=255, unique=True, blank=True)

    # Libellé d'affichage tel que fourni par la source, non structuré.
    circonscription = models.CharField(max_length=255, blank=True)

    # Clé de rapprochement avec Circonscription.departement_nom (recherche par
    # adresse ou carte) : les mandats AN n'ont pas le code INSEE, et les noms
    # de département sont uniques.
    departement_nom = models.CharField(max_length=100, blank=True)
    # Null pour un sénateur, élu du département entier.
    numero_circonscription = models.PositiveSmallIntegerField(null=True, blank=True)

    # Identifiant de la source (« PA718920 »), clé de rapprochement des imports.
    identifiant_source = models.CharField(max_length=100, unique=True)

    date_debut_mandat = models.DateField(null=True, blank=True)
    date_fin_mandat = models.DateField(null=True, blank=True)

    # Posé par chaque import, pas déduit de date_fin_mandat : certaines sources
    # ne datent pas les mandats, et une date de fin peut être théorique.
    mandat_en_cours = models.BooleanField(default=False)

    # Biographie et contact, tels que publiés par la source de chaque chambre :
    # vides quand elle ne les donne pas (dump de repli du Sénat, mail « Non
    # public »), jamais déduits.
    date_naissance = models.DateField(null=True, blank=True)
    lieu_naissance = models.CharField(max_length=255, blank=True)
    profession = models.CharField(max_length=255, blank=True)
    email = models.EmailField(blank=True)

    # Page de l'élu à la Haute Autorité pour la transparence de la vie
    # publique (déclarations d'intérêts et d'activités) : lien donné par l'AN.
    url_hatvp = models.URLField(blank=True)

    # Article de Wikipédia en français : trouvé par Wikidata depuis
    # l'identifiant officiel (importer_liens_wikipedia), jamais par le nom,
    # que partagent des homonymes.
    url_wikipedia = models.URLField(blank=True)

    # Photo officielle à copier : donnée par le Parlement européen, reconstruite
    # pour l'AN depuis l'identifiant (aucune adresse dans l'open data). Le site
    # n'affiche jamais cette adresse : il sert sa copie (PhotoElu).
    url_photo_source = models.URLField(blank=True)

    class Meta:
        ordering = ["nom", "prenom"]
        verbose_name = "Élu"
        verbose_name_plural = "Élus"

    def __str__(self) -> str:
        return f"{self.prenom} {self.nom} ({self.get_chambre_display()})"

    def parti_a_la_date(self, date):
        """
        Parti de l'élu à `date` (celle d'un scrutin), ou None : un élu peut
        changer de groupe en cours de mandat. Parcourt appartenances.all() pour
        profiter d'un prefetch_related de l'appelant.
        """
        for appartenance in self.appartenances.all():
            if appartenance.date_debut <= date and (
                appartenance.date_fin is None or appartenance.date_fin >= date
            ):
                return appartenance.parti
        return None

    @property
    def dernier_parti(self):
        """
        Dernier parti connu, même terminé, ou None : pour l'affichage d'un repère
        parti, y compris pour un ancien élu. Repose sur l'ordre -date_debut.
        """
        appartenances = list(self.appartenances.all())
        return appartenances[0].parti if appartenances else None

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(f"{self.prenom}-{self.nom}")
            slug = base
            suffix = 1
            while Elu.objects.exclude(pk=self.pk).filter(slug=slug).exists():
                suffix += 1
                slug = f"{base}-{suffix}"
            self.slug = slug
        super().save(*args, **kwargs)


class Commission(models.Model):
    """
    Commission permanente d'une chambre : la fonction d'un parlementaire au
    quotidien (où il examine les textes avant la séance), affichée sur sa
    fiche.
    """

    # AN : uid de l'organe (« PO59048 »). Sénat : « SENAT:<slug du libellé> »,
    # la source ne donnant que le libellé de la commission.
    identifiant_source = models.CharField(max_length=100, unique=True)
    chambre = models.CharField(max_length=5, choices=CHAMBRE_CHOICES)
    libelle = models.CharField(max_length=255)
    libelle_abrege = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["chambre", "libelle"]
        verbose_name = "Commission"
        verbose_name_plural = "Commissions"

    def __str__(self) -> str:
        return self.libelle


class MembreCommission(models.Model):
    """
    Appartenance actuelle d'un élu à une commission, avec sa qualité
    (membre, président, rapporteur général...). État courant seulement :
    les sources ne publient que les commissions en cours, chaque import
    remplace donc celles des élus qu'il couvre.
    """

    elu = models.ForeignKey(Elu, on_delete=models.CASCADE, related_name="commissions")
    commission = models.ForeignKey(Commission, on_delete=models.CASCADE, related_name="membres")
    # Vide quand la source ne la précise pas (Sénat).
    qualite = models.CharField(max_length=100, blank=True)
    date_debut = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["commission__libelle"]
        verbose_name = "Membre d'une commission"
        verbose_name_plural = "Membres d'une commission"
        constraints = [
            models.UniqueConstraint(
                fields=["elu", "commission"], name="membre_commission_unique_par_elu"
            )
        ]

    def __str__(self) -> str:
        return f"{self.elu} — {self.commission}"


class GroupeParlementaire(models.Model):
    """
    Groupe d'études ou d'amitié de l'Assemblée : les sujets et les pays
    auxquels un député a choisi de s'intéresser, en dehors de sa commission.
    À ne pas confondre avec son groupe politique (Parti).
    """

    TYPE_ETUDES = "GE"
    TYPE_ETUDES_INTERNATIONAL = "GEVI"
    TYPE_AMITIE = "GA"
    # Codes de la source (`codeType` de l'organe).
    TYPE_CHOICES = [
        (TYPE_ETUDES, "Groupe d'études"),
        (TYPE_ETUDES_INTERNATIONAL, "Groupe d'études à vocation internationale"),
        (TYPE_AMITIE, "Groupe d'amitié"),
    ]

    identifiant_source = models.CharField(max_length=100, unique=True)
    type = models.CharField(max_length=4, choices=TYPE_CHOICES)
    libelle = models.CharField(max_length=255)

    class Meta:
        ordering = ["libelle"]
        verbose_name = "Groupe d'études ou d'amitié"
        verbose_name_plural = "Groupes d'études et d'amitié"

    def __str__(self) -> str:
        return self.libelle


class MembreGroupe(models.Model):
    """
    Appartenance actuelle d'un député à un groupe d'études ou d'amitié, avec
    sa qualité. État courant seulement, remplacé à chaque import.
    """

    elu = models.ForeignKey(Elu, on_delete=models.CASCADE, related_name="groupes")
    groupe = models.ForeignKey(
        GroupeParlementaire, on_delete=models.CASCADE, related_name="membres"
    )
    qualite = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["groupe__libelle"]
        verbose_name = "Membre d'un groupe d'études ou d'amitié"
        verbose_name_plural = "Membres d'un groupe d'études ou d'amitié"
        constraints = [
            models.UniqueConstraint(
                fields=["elu", "groupe"], name="membre_groupe_unique_par_elu"
            )
        ]

    def __str__(self) -> str:
        return f"{self.elu} — {self.groupe}"


class Collaborateur(models.Model):
    """
    Collaborateur actuel d'un député, déclaré à l'Assemblée. Personne privée :
    ni recherche, ni API, ni admin, et une page écartée des moteurs de
    recherche. Aucun historique : chaque import remplace toute la table, un
    nom retiré par la source disparaît donc du site.
    """

    elu = models.ForeignKey(Elu, on_delete=models.CASCADE, related_name="collaborateurs")
    civilite = models.CharField(max_length=20, blank=True)
    prenom = models.CharField(max_length=150)
    nom = models.CharField(max_length=150)

    class Meta:
        ordering = ["nom", "prenom"]
        verbose_name = "Collaborateur"
        verbose_name_plural = "Collaborateurs"

    def __str__(self) -> str:
        return f"{self.prenom} {self.nom}"


class PhotoElu(models.Model):
    """
    Copie locale de la photo officielle d'un élu, servie par le site
    lui-même : afficher une fiche n'envoie aucune requête (ni l'adresse IP
    du visiteur) à un site tiers. Table à part pour ne pas charger les
    octets de l'image avec chaque élu.
    """

    elu = models.OneToOneField(
        Elu, on_delete=models.CASCADE, primary_key=True, related_name="photo"
    )
    contenu = models.BinaryField()
    type_mime = models.CharField(max_length=50)
    # Adresse copiée : si celle de l'élu change, la copie est refaite.
    url_source = models.URLField()
    # Empreinte du contenu, servie en ETag : le navigateur revalide sans
    # retélécharger une photo inchangée.
    empreinte = models.CharField(max_length=64)
    mise_a_jour = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Photo d'un élu"
        verbose_name_plural = "Photos des élus"

    def __str__(self) -> str:
        return f"Photo de {self.elu}"
