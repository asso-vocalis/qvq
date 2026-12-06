from django.db import migrations

# 1h après l'import des scrutins Sénat (apps.scrutins, 7h00) : cette tâche ne
# fait que résoudre des identifiants Elu/Scrutin déjà en base (voir docstring
# de importer_votes_depuis_senat) et importe à la volée les sénateurs
# "ANCIEN" rencontrés dans les votes — délai large pour laisser le temps à
# l'import des scrutins Sénat de terminer (~5 min en pratique, une requête
# HTTP par scrutin, pas d'archive bulk côté Sénat).
HEURE = 8
MINUTE = 0

TACHE = "apps.votes.tasks.importer_votes_depuis_senat"
NOM = "Import quotidien des votes (Sénat)"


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
        ("votes", "0002_planification_import_votes"),
        ("scrutins", "0007_planification_import_scrutins_senat"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
