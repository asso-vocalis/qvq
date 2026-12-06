from django.db import migrations

# Après le dernier import d'élus de la journée (Parlement européen, 9 h) : un
# parlementaire qui vient d'entrer en mandat reçoit ses mandats locaux.
HEURE = 12
MINUTE = 0

TACHE = "apps.elus_territoriaux.tasks.rattacher_elus_territoriaux_aux_parlementaires"
NOM = "Rattachement quotidien des mandats locaux aux parlementaires"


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
        ("elus_territoriaux", "0012_eluterritorial_elu"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
