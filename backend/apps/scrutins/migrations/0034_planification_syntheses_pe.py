from django.db import migrations

# 10h45 : après l'import des scrutins PE (10h00), qui crée les Loi des
# procédures nouvelles, et avant l'assignation des thématiques (11h00).
# L'Observatoire législatif est un autre serveur que l'API des votes PE
# (10h30) : pas de limite de débit partagée.
HEURE = 10
MINUTE = 45
TACHE = "apps.scrutins.tasks.importer_syntheses_parlement_europeen"
NOM = "Import quotidien des synthèses des textes adoptés (Parlement européen)"


def planifier(apps, schema_editor):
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


def deplanifier(apps, schema_editor):
    apps.get_model("django_celery_beat", "PeriodicTask").objects.filter(task=TACHE).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0033_loi_synthese"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(planifier, deplanifier),
    ]
