from django.db import migrations

# Recalcul quotidien des couleurs de la carte (voir
# apps.territoires.tasks.recalculer_cartes_politiques), juste après le dernier
# import d'élus et de partis du jour : AN à 03:00/03:30, Sénat à 06:00/06:30
# (le Parlement européen, à 09:00, ne compte pas : les couleurs ne portent
# que sur les députés et sénateurs). Sans cette planification, un changement
# de groupe ou un nouvel élu laissait la carte avec une couleur périmée
# jusqu'à une relance manuelle. Une exécution par jour plutôt qu'un
# déclenchement à la fin de chaque import : un import en échec n'empêche pas
# le recalcul sur les données de la veille, et les apps d'élus ne dépendent
# pas de apps.territoires.
HEURE = 6
MINUTE = 45

TACHE = "apps.territoires.tasks.recalculer_cartes_politiques"
NOM = "Recalcul quotidien des couleurs politiques de la carte"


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
        ("territoires", "0003_communes_plusieurs_circonscriptions"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
