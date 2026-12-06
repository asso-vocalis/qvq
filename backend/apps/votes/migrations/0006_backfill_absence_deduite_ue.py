from django.db import migrations


def marquer_absences_deduites_ue(apps, schema_editor):
    """
    Backfill ponctuel : les 52 832 Vote(position=ABSENT, scrutin__chambre=UE)
    déjà en base (créés le 2026-08-11 par votants_absents_par_complement,
    avant l'existence du champ absence_deduite) sont TOUS des absences
    déduites par complément — le Parlement européen ne fournit aucune liste
    d'absents explicite (voir apps.votes.tasks.votes_depuis_decision_pe),
    contrairement à l'AN/Sénat. Les futures lignes créées par
    apps.votes.tasks._importer_votes_pe positionnent déjà ce champ
    directement à la création, cette migration ne rattrape que l'historique.
    """
    Vote = apps.get_model("votes", "Vote")
    Vote.objects.filter(scrutin__chambre="UE", position="ABSENT").update(
        absence_deduite=True
    )


class Migration(migrations.Migration):

    dependencies = [
        ("votes", "0005_ajoute_absence_deduite"),
    ]

    operations = [
        migrations.RunPython(
            marquer_absences_deduites_ue, migrations.RunPython.noop
        ),
    ]
