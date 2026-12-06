from django.db import migrations

# Décalé après le pipeline AN complet (elus 3h00 -> ... -> votes 5h00, fini
# vers 5h03 en pratique) pour ne pas cumuler la charge réseau/CPU des deux
# imports en même temps ; doit tourner avant apps.partis (import quotidien,
# cf. docstring de importer_elus_depuis_senat) : partis Sénat est planifié 30
# min plus tard pour lui laisser le temps de terminer.
HEURE = 6
MINUTE = 0

TACHE = "apps.elus.tasks.importer_elus_depuis_senat"
NOM = "Import quotidien des élus (Sénat)"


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
        ("elus", "0003_planification_import_elus"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
