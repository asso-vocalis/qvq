from django.db import migrations

# 1h après l'import des scrutins (apps.scrutins, 4h00) : cette tâche ne fait
# que résoudre des identifiants Elu/Scrutin déjà en base (voir docstring de
# importer_votes_depuis_source), et retélécharge la même archive scrutins
# (~25 Mo) — délai plus large que les autres imports pour lui laisser le temps
# de terminer.
HEURE = 5
MINUTE = 0

TACHE = "apps.votes.tasks.importer_votes_depuis_source"
NOM = "Import quotidien des votes (AN)"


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
        ("votes", "0001_initial"),
        ("scrutins", "0006_planification_imports_scrutins"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
