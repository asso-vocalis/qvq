from django.db import migrations

# Après l'import des élus PE (voir apps/elus/migrations/
# 0010_planification_import_elus_parlement_europeen.py, 9h00) : cette tâche
# a besoin des Elu(chambre="PE") déjà en base pour créer les
# AppartenancePartis.
HEURE = 9
MINUTE = 30

TACHE = "apps.partis.tasks.importer_partis_depuis_parlement_europeen"
NOM = "Import quotidien des partis nationaux et appartenances (Parlement européen, France)"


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
        ("partis", "0008_planification_import_partis_senat"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
