from django.db import migrations

# Même créneau nocturne mensuel que les tâches RNE/COG existantes (voir
# 0002_planification_import_elus_territoriaux et
# 0004_planification_import_communes_referentiel), placé après elles
# (02:00-03:40 déjà occupés) :
# - 04:00 : import DILA (04:45 de marge avant le rattachement, le temps de
#   télécharger/parser les ~364 Mo de l'archive, voir integrations/
#   annuaire_administration.py).
# - 04:45 : rattachement EluTerritorial -> CollectiviteTerritoriale, doit
#   tourner après les 4 imports RNE, l'import COG (CommuneReferentiel) et
#   l'import DILA pour disposer de tout ce dont il a besoin. Reste sans
#   risque même si l'un d'eux dépasse cette marge un mois donné : la tâche
#   de rattachement est idempotente et sûre à rejouer (voir sa docstring).
PLANIFICATIONS = [
    (4, 0, "apps.elus_territoriaux.tasks.importer_collectivites_territoriales", "Import mensuel des collectivités territoriales (contact, DILA)"),
    (4, 45, "apps.elus_territoriaux.tasks.rattacher_elus_territoriaux_a_leur_collectivite", "Rattachement mensuel élus territoriaux -> collectivité"),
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
        ("elus_territoriaux", "0006_eluterritorial_slug"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
