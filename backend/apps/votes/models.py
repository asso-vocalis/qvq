from django.db import models


class Vote(models.Model):
    """Position d'un élu sur un scrutin : la donnée centrale du site."""

    POSITION_POUR = "POUR"
    POSITION_CONTRE = "CONTRE"
    POSITION_ABSTENTION = "ABSTENTION"
    POSITION_ABSENT = "ABSENT"
    POSITION_CHOICES = [
        (POSITION_POUR, "Pour"),
        (POSITION_CONTRE, "Contre"),
        (POSITION_ABSTENTION, "Abstention"),
        (POSITION_ABSENT, "Absent"),
    ]

    # Pas d'index propre : l'index unique (elu, scrutin) le couvre déjà.
    elu = models.ForeignKey(
        "elus.Elu", on_delete=models.CASCADE, related_name="votes", db_index=False
    )
    scrutin = models.ForeignKey(
        "scrutins.Scrutin", on_delete=models.CASCADE, related_name="votes"
    )
    position = models.CharField(max_length=10, choices=POSITION_CHOICES)
    # Absence calculée par complément (élu en mandat absent des listes), pas
    # lue dans la source : le Parlement européen ne publie pas les absents.
    # Toujours False pour l'AN et le Sénat.
    absence_deduite = models.BooleanField(default=False)
    # Numéro du siège de l'élu au moment du vote, lu dans la source (AN :
    # numPlace, Sénat : siege). Null quand la source ne le donne pas
    # (Parlement européen, archives anciennes de l'AN).
    siege = models.PositiveSmallIntegerField(null=True, blank=True)
    # Vote confié à un collègue par un député absent (AN : parDelegation).
    # Null = inconnu : le Sénat ne publie pas cette donnée et la délégation
    # n'existe pas au Parlement européen ; False affirmerait un vote en
    # personne que la source ne dit pas.
    par_delegation = models.BooleanField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["elu", "scrutin"], name="unique_vote_par_elu_et_scrutin"
            )
        ]
        ordering = ["scrutin", "elu"]
        verbose_name = "Vote"
        verbose_name_plural = "Votes"

    def __str__(self) -> str:
        return f"{self.elu} — {self.scrutin} : {self.get_position_display()}"
