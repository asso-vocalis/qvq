from django.db import migrations

# 11h00 : après le dernier import quotidien susceptible de créer/mettre à
# jour une Loi (scrutins PE, 10h00 — voir apps/scrutins/migrations/
# 0012_planification_import_scrutins_parlement_europeen.py), pour être sûr
# que la journée d'imports AN/Sénat/UE est terminée avant de reclasser.
HEURE = 11
MINUTE = 0
TACHE = "apps.scrutins.tasks.assigner_thematiques_lois"
NOM = "Assignation quotidienne des thématiques de Loi (mots-clés)"


def creer_planification(apps, schema_editor):
    CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")

    crontab, _ = CrontabSchedule.objects.get_or_create(
        minute=str(MINUTE),
        hour=str(HEURE),
        day_of_week="*",
        day_of_month="*",
        month_of_year="*",
        timezone="Europe/Paris",
    )
    PeriodicTask.objects.get_or_create(
        task=TACHE,
        defaults={"name": NOM, "crontab": crontab},
    )


def supprimer_planification(apps, schema_editor):
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    PeriodicTask.objects.filter(task=TACHE).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0016_seed_thematiques"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
