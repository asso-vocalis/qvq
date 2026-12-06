from django.db import migrations

# 30 min après l'import des partis (apps.partis, 3h30) : importer_votes_depuis_source
# (apps.votes) a besoin des Scrutin déjà en base, d'où l'ordre.
HEURE_SCRUTINS = 4
MINUTE_SCRUTINS = 0
TACHE_SCRUTINS = "apps.scrutins.tasks.importer_scrutins_depuis_source"
NOM_SCRUTINS = "Import quotidien des scrutins et lois (AN)"

# Fréquence plus faible que les autres imports (voir docstring de
# importer_exposes_sommaires_depuis_source : un exposé sommaire ne change
# jamais après le dépôt de l'amendement) : hebdomadaire plutôt que quotidien,
# le dimanche après l'import quotidien des scrutins du jour.
JOUR_SEMAINE_EXPOSES = "0"  # dimanche
HEURE_EXPOSES = 5
MINUTE_EXPOSES = 0
TACHE_EXPOSES = "apps.scrutins.tasks.importer_exposes_sommaires_depuis_source"
NOM_EXPOSES = "Import hebdomadaire des exposés sommaires d'amendements (AN)"


def creer_planifications(apps, schema_editor):
    CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")

    crontab_scrutins, _ = CrontabSchedule.objects.get_or_create(
        minute=str(MINUTE_SCRUTINS),
        hour=str(HEURE_SCRUTINS),
        day_of_week="*",
        day_of_month="*",
        month_of_year="*",
        timezone="Europe/Paris",
    )
    PeriodicTask.objects.get_or_create(
        task=TACHE_SCRUTINS,
        defaults={"name": NOM_SCRUTINS, "crontab": crontab_scrutins},
    )

    crontab_exposes, _ = CrontabSchedule.objects.get_or_create(
        minute=str(MINUTE_EXPOSES),
        hour=str(HEURE_EXPOSES),
        day_of_week=JOUR_SEMAINE_EXPOSES,
        day_of_month="*",
        month_of_year="*",
        timezone="Europe/Paris",
    )
    PeriodicTask.objects.get_or_create(
        task=TACHE_EXPOSES,
        defaults={"name": NOM_EXPOSES, "crontab": crontab_exposes},
    )


def supprimer_planifications(apps, schema_editor):
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    PeriodicTask.objects.filter(task__in=[TACHE_SCRUTINS, TACHE_EXPOSES]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0005_scrutin_expose_sommaire"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planifications, supprimer_planifications),
    ]
