from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db import models
from django.db.models.functions import Upper
from django.utils.text import slugify

from apps.elus.models import CHAMBRE_CHOICES, Elu
from config.recherche import SansAccent
from integrations import assemblee_nationale as an


class Thematique(models.Model):
    """
    Thème de politique publique (finances, sécurité, social...) pour filtrer
    les lois par sujet. Liste fixe, décidée en équipe ; un texte peut en
    avoir plusieurs, assignés par mots-clés (MotCle).
    """

    # Identifiant stable, indépendant du nom : sert à l'URL de filtre
    # (?thematique=<code>) et au thème par défaut.
    code = models.SlugField(max_length=50, unique=True)
    nom = models.CharField(max_length=100)

    # Ordre d'affichage : thèmes fréquents en tête, « Autre » en dernier.
    ordre = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "nom"]
        verbose_name = "Thématique"
        verbose_name_plural = "Thématiques"

    def __str__(self) -> str:
        return self.nom


class MotCle(models.Model):
    """
    Mot-clé dont la présence dans le titre d'une loi lui donne une
    thématique. En base plutôt que dans le code, pour corriger les règles
    depuis l'admin, sans déploiement.
    """

    thematique = models.ForeignKey(Thematique, on_delete=models.CASCADE, related_name="mots_cles")

    # Sous-chaîne du titre, sans casse : un mot trop générique classe à tort
    # (« sécurité » dans « sécurité sociale »).
    mot = models.CharField(max_length=100)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["thematique", "mot"], name="mot_cle_unique_par_thematique"
            )
        ]
        ordering = ["thematique__ordre", "mot"]
        verbose_name = "Mot-clé de thématique"
        verbose_name_plural = "Mots-clés de thématique"

    def __str__(self) -> str:
        return f"{self.mot} → {self.thematique}"


# Suffixe du titre d'un vote final du Parlement européen, ajouté à l'import :
# c'est par lui que le site reconnaît un vote sur l'ensemble au Parlement.
SUFFIXE_VOTE_FINAL_UE = " — vote final"


class Loi(models.Model):
    """
    Un dossier législatif (projet, proposition de loi ou de résolution) qui
    regroupe les scrutins d'un même texte : un citoyen pense « la loi sur
    X », pas « scrutin n° 1425 ».

    Le rattachement des scrutins est partiel par nature : la source ne relie
    qu'une partie d'entre eux à leur dossier, d'où Scrutin.loi nullable et
    les rattachements complémentaires (dossiers, exposés sommaires). Une loi
    peut aussi n'avoir aucun scrutin : tout texte examiné a la sienne (voir
    EtapeLoi).
    """

    titre = models.CharField(max_length=500)
    chambre = models.CharField(max_length=5, choices=CHAMBRE_CHOICES)

    # Identifiant du dossier dans la source, clé de rapprochement des imports.
    identifiant_source = models.CharField(max_length=100, unique=True)

    url_source = models.URLField(max_length=500, blank=True)

    # Procédure selon le dossier AN (« Proposition de loi ordinaire », « Projet
    # de loi de finances de l'année ») ; vide sans dossier AN.
    nature = models.CharField(max_length=100, blank=True)

    # Synthèse officielle du texte adopté, rédigée par le Parlement européen
    # (Observatoire législatif), en texte brut : vide pour l'AN et le Sénat,
    # et tant que le PE ne l'a pas publiée, quelques semaines après le vote.
    synthese = models.TextField(blank=True)

    # Slug du même texte au Sénat (« pjl25-635 »), pour une loi AN : clé de
    # rapprochement, les scrutins et rôles du Sénat de ce texte vont sur cette
    # loi (une loi, une fiche ; voir fusionner_lois_senat). Null plutôt que
    # vide, pour que l'unicité ne porte que sur les lois qui en ont un.
    identifiant_senat = models.CharField(max_length=100, unique=True, null=True, blank=True)

    # Généré à la création, jamais recalculé : une URL publiée ne change pas.
    slug = models.SlugField(max_length=255, unique=True, blank=True)

    # Assigné par mots-clés (assigner_thematiques_lois), jamais à la main ;
    # un texte peut relever de plusieurs thèmes.
    thematiques = models.ManyToManyField(Thematique, related_name="lois", blank=True)

    STATUT_DEPOSEE = "DEPOSEE"
    STATUT_EN_COMMISSION = "EN_COMMISSION"
    STATUT_EN_SEANCE = "EN_SEANCE"
    STATUT_EN_NAVETTE = "EN_NAVETTE"
    STATUT_EN_CMP = "EN_CMP"
    STATUT_ADOPTEE = "ADOPTEE"
    STATUT_PROMULGUEE = "PROMULGUEE"
    STATUT_REJETEE = "REJETEE"
    STATUT_RETIREE = "RETIREE"
    STATUT_CENSUREE = "CENSUREE"
    STATUT_NON_ABOUTI = "NON_ABOUTI"
    STATUT_CHOICES = [
        (STATUT_DEPOSEE, "Déposée"),
        (STATUT_EN_COMMISSION, "En commission"),
        # Pas « En discussion » : un examen interrompu faute de temps reste à ce
        # statut indéfiniment.
        (STATUT_EN_SEANCE, "Discussion entamée en séance"),
        (STATUT_EN_NAVETTE, "En navette"),
        (STATUT_EN_CMP, "En commission mixte paritaire"),
        (STATUT_ADOPTEE, "Adoptée définitivement"),
        (STATUT_PROMULGUEE, "Promulguée"),
        (STATUT_REJETEE, "Rejetée"),
        (STATUT_RETIREE, "Retirée"),
        (STATUT_CENSUREE, "Censurée par le Conseil constitutionnel"),
        # Pas « caduque » : juridiquement, un texte transmis au Sénat ne l'est
        # pas ; mais dans les deux cas, son examen s'est arrêté.
        (STATUT_NON_ABOUTI, "Non abouti (législature terminée)"),
    ]
    # Filtre « En cours d'examen » de la liste des lois.
    STATUTS_EN_COURS = [
        STATUT_DEPOSEE,
        STATUT_EN_COMMISSION,
        STATUT_EN_SEANCE,
        STATUT_EN_NAVETTE,
        STATUT_EN_CMP,
    ]

    # Dénormalisé à l'import (statut_depuis_etapes) : le calcul, en Python sur
    # toutes les étapes, ne s'exprime pas en SQL pour trier ou filtrer. Vide
    # sans étape connue (lois du Sénat) : le site se replie alors sur le
    # dernier vote sur l'ensemble.
    statut = models.CharField(max_length=20, choices=STATUT_CHOICES, blank=True)

    # Chambre où se trouve le texte (ou qui l'a rejeté, retiré) ; vide quand
    # la notion n'a pas de sens (adopté, promulgué, en CMP).
    statut_chambre = models.CharField(max_length=5, choices=CHAMBRE_CHOICES, blank=True)

    class Meta:
        ordering = ["titre"]
        verbose_name = "Loi"
        verbose_name_plural = "Lois"

    def __str__(self) -> str:
        return self.titre

    @property
    def libelle_statut(self) -> str:
        """Statut en toutes lettres, avec la chambre concernée quand elle compte."""
        dans = {"AN": "à l'Assemblée", "SENAT": "au Sénat"}.get(self.statut_chambre)
        par = {"AN": "par l'Assemblée", "SENAT": "par le Sénat"}.get(self.statut_chambre)
        if self.statut == self.STATUT_EN_NAVETTE and dans:
            return f"Transmise {dans}"
        en_cours_dans_une_chambre = {
            self.STATUT_EN_COMMISSION,
            self.STATUT_EN_SEANCE,
            self.STATUT_DEPOSEE,
        }
        if self.statut in en_cours_dans_une_chambre and dans:
            return f"{self.get_statut_display()} {dans}"
        if self.statut in {self.STATUT_REJETEE, self.STATUT_RETIREE} and par:
            return f"{self.get_statut_display()} {par}"
        return self.get_statut_display()

    @property
    def famille_statut(self) -> str:
        """
        Issue du texte en une famille (adoptee, rejetee, en_cours, arretee),
        pour une pastille de couleur lisible d'un coup d'œil comme une
        position de vote. Sans statut (lois du Sénat sans étapes), le dernier
        vote sur l'ensemble, quand la liste des lois l'a annoté, en tient lieu.
        """
        if self.statut:
            return {
                self.STATUT_ADOPTEE: "adoptee",
                self.STATUT_PROMULGUEE: "adoptee",
                self.STATUT_REJETEE: "rejetee",
                self.STATUT_CENSUREE: "rejetee",
                self.STATUT_RETIREE: "arretee",
                self.STATUT_NON_ABOUTI: "arretee",
            }.get(self.statut, "en_cours")
        resultat = getattr(self, "resultat_dernier_ensemble", None)
        return {"ADOPTE": "adoptee", "REJETE": "rejetee"}.get(resultat, "en_cours")

    # Type d'une procédure du Parlement européen, lu dans sa référence
    # (« 2025/0102(COD) » → COD), en libellé court pour un badge.
    TYPES_PROCEDURE_UE = {
        "COD": "Procédure législative",
        "CNS": "Consultation",
        "APP": "Approbation",
        "NLE": "Approbation",
        "AVC": "Avis conforme",
        "RSP": "Résolution",
        "INI": "Rapport d'initiative",
        "INL": "Initiative législative",
        "BUD": "Budget",
        "BUI": "Budget",
        "DEC": "Décharge budgétaire",
        "IMM": "Immunité",
        "REG": "Règlement intérieur",
        "DEA": "Acte délégué",
        "RPS": "Mesure d'exécution",
        "ACI": "Accord interinstitutionnel",
        "INS": "Procédure institutionnelle",
        "RSO": "Organisation du Parlement",
    }

    # Une sous-procédure (« 2025/0571R(APP) ») a sa propre nature, qui prime.
    TYPES_SOUS_PROCEDURE_UE = {
        "R": "Rapport intérimaire",
        "M": "Résolution",
    }

    @property
    def type_procedure(self) -> str:
        """Type de procédure en toutes lettres, pour une Loi du Parlement européen."""
        if self.chambre != "UE":
            return ""
        numero, _, code = self.identifiant_source.partition("(")
        if numero[-1:] in self.TYPES_SOUS_PROCEDURE_UE:
            return self.TYPES_SOUS_PROCEDURE_UE[numero[-1]]
        return self.TYPES_PROCEDURE_UE.get(code.rstrip(")"), "Procédure européenne")

    @property
    def chambres(self) -> list[str]:
        """Chambres qui ont un dossier pour ce texte (voir identifiant_senat)."""
        if self.chambre == "AN" and self.identifiant_senat:
            return ["AN", "SENAT"]
        return [self.chambre]

    @property
    def url_senat(self) -> str:
        """Page du dossier au Sénat, pour une Loi AN qui en a un."""
        if not self.identifiant_senat:
            return ""
        return f"https://www.senat.fr/dossier-legislatif/{self.identifiant_senat}.html"

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.titre)[:250]
            slug = base
            suffix = 1
            while Loi.objects.exclude(pk=self.pk).filter(slug=slug).exists():
                suffix += 1
                slug = f"{base}-{suffix}"
            self.slug = slug
        super().save(*args, **kwargs)


def filtre_legislature_an(legislature, chemin=""):
    """
    Filtre des scrutins AN de `legislature` (voir Scrutin.periode) ;
    `chemin` préfixe la relation, ex. "scrutin__" depuis Vote.
    """
    return models.Q(**{f"{chemin}chambre": "AN", f"{chemin}periode": legislature})


class Scrutin(models.Model):
    """
    Un scrutin public, à l'Assemblée, au Sénat ou au Parlement européen ; les
    positions des élus sont dans apps.votes.Vote.
    """

    RESULTAT_ADOPTE = "ADOPTE"
    RESULTAT_REJETE = "REJETE"
    RESULTAT_CHOICES = [
        (RESULTAT_ADOPTE, "Adopté"),
        (RESULTAT_REJETE, "Rejeté"),
    ]

    titre = models.CharField(max_length=500)
    description = models.TextField(blank=True)
    chambre = models.CharField(max_length=5, choices=CHAMBRE_CHOICES)
    date_scrutin = models.DateField()

    # Législature (AN, « 17 ») ou session (Sénat, « 2020 ») ; vide pour le
    # Parlement européen. Champ indexé plutôt qu'une recherche dans
    # identifiant_source, qu'aucun index ne peut servir.
    periode = models.CharField(max_length=4, blank=True)

    # Résultat officiel ; vide s'il n'est pas connu.
    resultat = models.CharField(max_length=10, choices=RESULTAT_CHOICES, blank=True)

    # Justification de l'auteur de l'amendement, texte officiel jamais
    # reformulé ; vide si l'amendement n'a pas pu être retrouvé.
    expose_sommaire = models.TextField(blank=True)

    TYPE_ORDINAIRE = "ORDINAIRE"
    TYPE_SOLENNEL = "SOLENNEL"
    TYPE_TRIBUNE = "TRIBUNE"
    TYPE_MOTION_CENSURE = "MOTION_CENSURE"
    TYPE_CONGRES = "CONGRES"
    TYPE_CHOICES = [
        (TYPE_ORDINAIRE, "Scrutin public ordinaire"),
        (TYPE_SOLENNEL, "Scrutin public solennel"),
        (TYPE_TRIBUNE, "Scrutin à la tribune"),
        (TYPE_MOTION_CENSURE, "Motion de censure"),
        (TYPE_CONGRES, "Scrutin solennel du Congrès"),
    ]
    # Scrutins annoncés où tous les députés sont attendus : ceux de la
    # « présence » que citent les élus. Sans la motion de censure, où seuls
    # les votes pour sont recensés.
    TYPES_SOLENNELS = [TYPE_SOLENNEL, TYPE_TRIBUNE]

    # Type selon l'AN ; vide au Sénat, au Parlement européen ou si inconnu.
    type_scrutin = models.CharField(max_length=20, choices=TYPE_CHOICES, blank=True)

    # Null quand la source ne relie pas le scrutin à un dossier (motions,
    # procédure, amendements). Index simple inutile : (loi, -date_scrutin)
    # couvre la recherche par loi.
    loi = models.ForeignKey(
        Loi,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="scrutins",
        db_index=False,
    )

    # Identifiant dans la source, clé de rapprochement des imports.
    identifiant_source = models.CharField(max_length=100, unique=True)

    url_source = models.URLField(max_length=500, blank=True)

    # Date + titre, généré à la création : les titres ne sont pas uniques.
    slug = models.SlugField(max_length=255, unique=True, blank=True)

    class Meta:
        ordering = ["-date_scrutin"]
        verbose_name = "Scrutin"
        verbose_name_plural = "Scrutins"
        indexes = [
            # Dernier scrutin d'une loi, cherché pour chaque loi des listes
            # (annoter_activite_lois) : sans lui, tous ses scrutins seraient
            # relus et triés.
            models.Index(fields=["loi", "-date_scrutin"], name="scrutin_loi_date_idx"),
            # Scrutins d'une législature/session (filtre_legislature_an, taux
            # de présence, /scrutins/?periode=), souvent bornés par date.
            models.Index(fields=["chambre", "periode", "date_scrutin"], name="scrutin_periode_idx"),
            # Recherche dans les titres (voir config/recherche.py). Inutile sur
            # Loi, bien plus petite.
            GinIndex(OpClass(Upper(SansAccent("titre")), name="gin_trgm_ops"), name="scrutin_titre_trgm"),
        ]

    def __str__(self) -> str:
        return f"{self.titre} ({self.date_scrutin})"

    @property
    def titre_dans_loi(self) -> str:
        """
        Titre sur la fiche de sa loi : sans l'intitulé du texte (déjà en titre
        de page) pour un scrutin du Parlement européen, complet sinon.
        """
        loi = self.loi if self.chambre == "UE" else None
        prefixe = f"{loi.titre} — " if loi else None
        if prefixe and self.titre.startswith(prefixe):
            reste = self.titre[len(prefixe):]
            return reste[:1].upper() + reste[1:]
        return self.titre

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(f"{self.date_scrutin}-{self.titre}")[:250]
            slug = base
            suffix = 1
            while Scrutin.objects.exclude(pk=self.pk).filter(slug=slug).exists():
                suffix += 1
                slug = f"{base}-{suffix}"
            self.slug = slug
        super().save(*args, **kwargs)


class EtapeLoi(models.Model):
    """
    Une étape de la vie d'un texte (dépôt, commission, séance, CMP, Conseil
    constitutionnel, promulgation...), dans l'une ou l'autre chambre. Les
    scrutins publics n'en racontent qu'une petite partie : l'essentiel se
    fait en commission, sans vote nominatif, et un texte peut être adopté à
    main levée. Les étapes rendent visible ce travail et donnent son statut
    à la loi. Importées de l'archive AN, qui couvre aussi le Sénat ; pour
    une loi du Sénat sans dossier AN, de la base « dosleg » du Sénat,
    traduite dans les mêmes codes d'acte.
    """

    # db_index=False : couvert par l'index composite de Meta.indexes.
    loi = models.ForeignKey(
        Loi, on_delete=models.CASCADE, related_name="etapes", db_index=False
    )

    # Préfixe « SNDL- » pour une étape lue dans dosleg : chaque import ne
    # supprime que les étapes de sa source.
    identifiant_source = models.CharField(max_length=100, unique=True)

    # Code brut de l'acte (« AN1-COM-FOND-REUNION ») : c'est lui, pas le
    # libellé, qui détermine le statut de la loi.
    code_acte = models.CharField(max_length=50)
    libelle = models.CharField(max_length=255)

    # Lecture de l'étape (racine de l'arbre source), dénormalisée pour grouper
    # la frise sans reconstruire l'arbre.
    phase = models.CharField(max_length=255)

    # Vide pour les étapes communes (CMP, Conseil constitutionnel, promulgation).
    chambre = models.CharField(max_length=5, choices=CHAMBRE_CHOICES, blank=True)

    # Nom de la commission, dénormalisé (les organes ne sont pas stockés) ;
    # vide hors commission ou pour un organe inconnu du référentiel.
    organe = models.CharField(max_length=255, blank=True)

    # Peut être future (réunion à l'agenda) : « prévue », sans effet sur le statut.
    date = models.DateField()

    # Départage les étapes d'une même journée ; une étape ajoutée depuis
    # dosleg à une loi AN vient après celles de l'AN (ORDRE_COMPLEMENT_DOSLEG).
    ordre = models.PositiveIntegerField()

    conclusion = models.CharField(max_length=255, blank=True)

    # Référence AN du texte de l'étape (« PIONANR5L17BTA0266 ») : adopté pour
    # une décision, de la commission pour un rapport, déposé pour un dépôt.
    # Référence plutôt qu'URL : l'adresse et le nom s'en déduisent (voir
    # url_texte). Vide sans texte (réunion, séance) et pour une étape dosleg.
    texte = models.CharField(max_length=40, blank=True)

    # Null pour une décision à main levée, le cas le plus fréquent.
    scrutin = models.ForeignKey(
        Scrutin, on_delete=models.SET_NULL, null=True, blank=True, related_name="etapes"
    )

    class Meta:
        ordering = ["loi", "date", "ordre"]
        verbose_name = "Étape d'un dossier législatif"
        verbose_name_plural = "Étapes d'un dossier législatif"
        indexes = [
            # Dernière étape passée d'une loi, même raison que l'index
            # (loi, -date_scrutin) de Scrutin.
            models.Index(fields=["loi", "-date", "-ordre"], name="etapeloi_loi_date_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.loi} — {self.libelle} ({self.date})"

    @property
    def url_texte(self) -> str:
        """Page officielle du texte de l'étape, "" sans texte ou adresse inconnue."""
        return an.url_document(self.texte, self.date)

    @property
    def libelle_texte(self) -> str:
        """
        « Texte adopté n° 266 » ; « rejeté » pour une décision de rejet,
        « déposé » au dépôt initial, « transmis » quand il arrive par la navette.
        """
        libelle = an.libelle_document(self.texte)
        if self.conclusion.lower().startswith("rejet"):
            return libelle.replace("Texte adopté", "Texte rejeté")
        if self.code_acte.endswith("-DEPOT"):
            initial = self.code_acte in {"AN1-DEPOT", "SN1-DEPOT"}
            return libelle.replace("Texte n°", "Texte déposé n°" if initial else "Texte transmis n°")
        return libelle


class RoleLoi(models.Model):
    """
    Auteur (signataire d'une proposition) ou rapporteur d'une loi, pour la
    fiche d'un élu : « les lois qu'il porte ». Rempli par l'AN (identifiants
    structurés) et par le Sénat (pages publiques, rattaché seulement à un
    sénateur déjà en base).
    """

    ROLE_AUTEUR = "AUTEUR"
    ROLE_RAPPORTEUR = "RAPPORTEUR"
    ROLE_RAPPORTEUR_AVIS = "RAPPORTEUR_AVIS"
    ROLE_RAPPORTEUR_SPECIAL = "RAPPORTEUR_SPECIAL"
    ROLE_RAPPORTEUR_GENERAL = "RAPPORTEUR_GENERAL"
    ROLE_CHOICES = [
        (ROLE_AUTEUR, "Auteur"),
        (ROLE_RAPPORTEUR, "Rapporteur"),
        (ROLE_RAPPORTEUR_AVIS, "Rapporteur pour avis"),
        (ROLE_RAPPORTEUR_SPECIAL, "Rapporteur spécial"),
        (ROLE_RAPPORTEUR_GENERAL, "Rapporteur général"),
    ]

    elu = models.ForeignKey(Elu, on_delete=models.CASCADE, related_name="roles_lois")
    loi = models.ForeignKey(Loi, on_delete=models.CASCADE, related_name="roles")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["elu", "loi", "role"], name="role_loi_unique_par_elu_et_loi"
            )
        ]
        ordering = ["loi__titre"]
        verbose_name = "Rôle sur un dossier législatif"
        verbose_name_plural = "Rôles sur un dossier législatif"

    def __str__(self) -> str:
        return f"{self.elu} — {self.get_role_display()} de {self.loi}"
