from django.db import migrations

# 30 min après l'import des élus Sénat (apps.elus, 6h00) : importer_partis_
# depuis_senat a besoin des Elu Sénat déjà en base (cf. docstring de la
# tâche). Doit tourner avant apps.scrutins (Sénat, 7h00).
HEURE = 6
MINUTE = 30

TACHE = "apps.partis.tasks.importer_partis_depuis_senat"
NOM = "Import quotidien des partis (Sénat)"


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
        ("partis", "0007_seed_position_politique_senat"),
        ("elus", "0004_planification_import_elus_senat"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
