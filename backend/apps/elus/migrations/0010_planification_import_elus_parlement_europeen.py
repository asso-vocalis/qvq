from django.db import migrations

# Après le pipeline AN/Sénat existant (3h00->8h30, voir les autres
# migrations "planification_import_*" de ce projet) : le PE prend la suite
# plutôt que de s'intercaler, pour ne rien décaler des créneaux déjà validés
# en production.
HEURE = 9
MINUTE = 0

TACHE = "apps.elus.tasks.importer_elus_depuis_parlement_europeen"
NOM = "Import quotidien des élus (Parlement européen, France, 10e mandature)"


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
        ("elus", "0009_alter_elu_chambre"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
