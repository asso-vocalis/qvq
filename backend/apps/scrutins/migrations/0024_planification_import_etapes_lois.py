from django.db import migrations

# Après les rattachements scrutin/dossier (4h30), pour que l'étape de décision
# d'un texte soit liée au Scrutin rattaché le jour même, et avant l'import des
# auteurs/rapporteurs (5h30), pour que les Loi créées ici (textes examinés
# sans scrutin public) les reçoivent dans le même run quotidien.
HEURE = 5
MINUTE = 15

TACHE = "apps.scrutins.tasks.importer_etapes_lois_depuis_source"
NOM = "Import quotidien des étapes des dossiers législatifs (AN)"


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
        ("scrutins", "0023_etapes_loi_et_statut"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
