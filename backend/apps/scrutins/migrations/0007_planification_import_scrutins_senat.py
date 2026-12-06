from django.db import migrations

# 30 min après l'import des partis Sénat (apps.partis, 6h30) : cette tâche
# n'a pas de dépendance directe aux Elu/Parti (elle upsert Scrutin/Loi), mais
# respecte le même ordre que côté AN par cohérence (cf. docstring de
# importer_scrutins_depuis_senat). Doit tourner avant apps.votes (Sénat,
# 8h00) — délai plus large que les autres imports Sénat, cette tâche fait
# une requête HTTP par scrutin (~5 min en pratique, pas d'archive bulk
# côté Sénat).
HEURE = 7
MINUTE = 0

TACHE = "apps.scrutins.tasks.importer_scrutins_depuis_senat"
NOM = "Import quotidien des scrutins et lois (Sénat)"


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
        ("scrutins", "0006_planification_imports_scrutins"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
