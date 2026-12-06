from django.db import migrations

# Doit tourner avant apps.partis (import quotidien, cf. docstring de
# importer_elus_depuis_source) : partis est planifié 30 min plus tard pour lui
# laisser le temps de terminer (~5 Mo à télécharger, pas de garantie d'ordre
# stricte entre deux entrées Celery Beat sinon).
HEURE = 3
MINUTE = 0

TACHE = "apps.elus.tasks.importer_elus_depuis_source"
NOM = "Import quotidien des élus (AN)"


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
        ("elus", "0002_elu_slug"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
