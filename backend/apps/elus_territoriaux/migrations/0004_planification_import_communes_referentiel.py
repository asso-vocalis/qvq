from django.db import migrations

# Même créneau nocturne mensuel que les 4 imports RNE (voir
# 0002_planification_import_elus_territoriaux), décalé après eux (03:20 pour
# le dernier, régions) pour ne pas cumuler les téléchargements en même temps.
# Aucune dépendance d'ordre réelle avec les tâches RNE (source différente,
# COG) : ce décalage est une simple précaution de charge, pas un
# séquencement requis.
HEURE = 3
MINUTE = 40

TACHE = "apps.elus_territoriaux.tasks.importer_communes_referentiel_depuis_source"
NOM = "Import mensuel du référentiel commune (COG INSEE)"


def creer_planification(apps, schema_editor):
    CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")

    crontab, _ = CrontabSchedule.objects.get_or_create(
        minute=str(MINUTE),
        hour=str(HEURE),
        day_of_week="*",
        day_of_month="1",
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
        ("elus_territoriaux", "0003_communereferentiel"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
