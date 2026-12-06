from django.db import migrations

# Après l'import des partis PE (9h30) : pas de dépendance stricte (les
# Scrutin PE ne référencent aucune Loi/Elu), mais garde le même ordre de
# créneaux que le reste du pipeline PE plutôt que de les entrelacer avec
# AN/Sénat.
HEURE = 10
MINUTE = 0

TACHE = "apps.scrutins.tasks.importer_scrutins_depuis_parlement_europeen"
NOM = "Import quotidien des scrutins (Parlement européen, France, 10e mandature)"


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
        ("scrutins", "0011_planification_import_rattachements_scrutin_dossier"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
