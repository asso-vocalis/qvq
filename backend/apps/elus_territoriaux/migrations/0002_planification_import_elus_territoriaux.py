from django.db import migrations

# Les 4 tâches sont indépendantes (un fichier RNE distinct chacune, aucune
# dépendance d'ordre) : étalées dans la nuit uniquement pour ne pas cumuler
# les 4 téléchargements en même temps, pas par nécessité de séquencement
# (contrairement à apps.elus/apps.partis, où l'ordre est requis).
# Le RNE est republié trimestriellement par le Ministère de l'Intérieur à une
# date qui varie ; un polling mensuel (le 1er de chaque mois) borne le
# décalage max à ~1 mois sans coût significatif, l'upsert étant idempotent.
PLANIFICATIONS = [
    (2, 0, "apps.elus_territoriaux.tasks.importer_elus_territoriaux_communes", "Import mensuel des élus territoriaux (communes, RNE)"),
    (2, 45, "apps.elus_territoriaux.tasks.importer_elus_territoriaux_epci", "Import mensuel des élus territoriaux (EPCI, RNE)"),
    (3, 15, "apps.elus_territoriaux.tasks.importer_elus_territoriaux_departementaux", "Import mensuel des élus territoriaux (départements, RNE)"),
    (3, 20, "apps.elus_territoriaux.tasks.importer_elus_territoriaux_regionaux", "Import mensuel des élus territoriaux (régions, RNE)"),
]


def creer_planification(apps, schema_editor):
    CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")

    for heure, minute, tache, nom in PLANIFICATIONS:
        crontab, _ = CrontabSchedule.objects.get_or_create(
            minute=str(minute),
            hour=str(heure),
            day_of_week="*",
            day_of_month="1",
            month_of_year="*",
            timezone="Europe/Paris",
        )
        PeriodicTask.objects.get_or_create(
            task=tache,
            defaults={"name": nom, "crontab": crontab},
        )


def supprimer_planification(apps, schema_editor):
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    PeriodicTask.objects.filter(task__in=[tache for _, _, tache, _ in PLANIFICATIONS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("elus_territoriaux", "0001_initial"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
