from django.db import migrations

# 30 min après l'import des élus (apps.elus, 3h00) : cette tâche a besoin des
# Elu déjà en base (voir docstring de importer_partis_depuis_source) ; ce délai
# lui laisse le temps de terminer avant de démarrer, sans mécanisme de chaînage
# Celery entre les deux tâches.
HEURE = 3
MINUTE = 30

TACHE = "apps.partis.tasks.importer_partis_depuis_source"
NOM = "Import quotidien des partis et appartenances (AN)"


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
        ("partis", "0003_appartenancepartis_unique_appartenance_elu_parti_date_debut"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
