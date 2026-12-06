from django.db import models
from django.utils.text import slugify


class Parti(models.Model):
    """Un parti ou groupe politique auquel des élus peuvent appartenir."""

    nom = models.CharField(max_length=200, unique=True)
    sigle = models.CharField(max_length=20, unique=True)

    couleur = models.CharField(max_length=7, default="#CCCCCC")

    # Généré à la création (save()), jamais recalculé.
    slug = models.SlugField(max_length=255, unique=True, blank=True)

    # Gauche-droite de -100 à 100, ordonne l'hémicycle des résultats. Aucune
    # source ne le fournit : réglé dans l'admin, 0 (centre) par défaut.
    position_politique = models.SmallIntegerField(default=0)

    # Identifiant de l'organe du groupe à l'Assemblée (« PO… »), repris à
    # l'import : il donne l'adresse de sa page officielle. Vide pour un parti
    # du Sénat ou du Parlement européen.
    identifiant_an = models.CharField(max_length=20, blank=True)

    # Déclaration politique du groupe (objectifs, positions), recopiée dans
    # l'admin depuis sa page officielle : l'open data ne la publie pas.
    declaration = models.TextField(blank=True)

    class Meta:
        ordering = ["nom"]
        verbose_name = "Parti"
        verbose_name_plural = "Partis"

    def __str__(self) -> str:
        return self.sigle

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.sigle)
            slug = base
            suffix = 1
            while Parti.objects.exclude(pk=self.pk).filter(slug=slug).exists():
                suffix += 1
                slug = f"{base}-{suffix}"
            self.slug = slug
        super().save(*args, **kwargs)


class AppartenancePartis(models.Model):
    """
    Appartenance d'un élu à un parti sur une période : garder l'historique
    permet d'afficher le parti de l'élu au moment de chaque scrutin.
    """

    elu = models.ForeignKey(
        "elus.Elu", on_delete=models.CASCADE, related_name="appartenances"
    )
    parti = models.ForeignKey(
        Parti, on_delete=models.CASCADE, related_name="appartenances"
    )
    date_debut = models.DateField()
    # Null tant que l'élu est membre.
    date_fin = models.DateField(null=True, blank=True)
    # Fonction dans le groupe telle que la source l'écrit, accordée
    # (« Présidente », « Membre apparenté »...) ; vide quand elle ne la
    # publie pas (Sénat, Parlement européen). Sert à mettre la présidence
    # en tête de la fiche du parti.
    qualite = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["-date_debut"]
        verbose_name = "Appartenance à un parti"
        verbose_name_plural = "Appartenances à un parti"
        # Clé naturelle de la source : upsert idempotent, seul date_fin change.
        constraints = [
            models.UniqueConstraint(
                fields=["elu", "parti", "date_debut"],
                name="unique_appartenance_elu_parti_date_debut",
            )
        ]

    def __str__(self) -> str:
        periode = f"{self.date_debut} → {self.date_fin or 'en cours'}"
        return f"{self.elu} — {self.parti} ({periode})"


class LogoParti(models.Model):
    """
    Logo d'un parti, déposé dans l'admin (aucune source ne le fournit) et
    servi par le site lui-même, comme la photo d'un élu (PhotoElu) : pas de
    stockage de fichiers à part, pas de requête vers un site tiers. Table à
    part pour ne pas charger les octets avec chaque parti.
    """

    parti = models.OneToOneField(
        Parti, on_delete=models.CASCADE, primary_key=True, related_name="logo"
    )
    contenu = models.BinaryField()
    type_mime = models.CharField(max_length=50)
    # Empreinte du contenu, servie en ETag : le navigateur revalide sans
    # retélécharger un logo inchangé.
    empreinte = models.CharField(max_length=64)
    mise_a_jour = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Logo d'un parti"
        verbose_name_plural = "Logos des partis"

    def __str__(self) -> str:
        return f"Logo de {self.parti}"
