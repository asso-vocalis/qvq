from django.db import migrations

# 30 min après l'import des votes AN (apps.votes, 5h00) : cette tâche n'a
# besoin que des Elu(chambre="AN") et Loi(chambre="AN") déjà en base (créés
# respectivement à 3h00 et 4h00), pas des votes eux-mêmes — mais on la place
# après l'ensemble du pipeline AN plutôt qu'entre deux étapes, pour ne pas
# faire concurrence à importer_votes_depuis_source pour la bande passante
# vers data.assemblee-nationale.fr. Toujours avant le début du pipeline
# Sénat (6h00), qu'elle ne concerne pas (voir RoleLoi, portée AN uniquement).
HEURE = 5
MINUTE = 30

TACHE = "apps.scrutins.tasks.importer_roles_legislatifs_depuis_source"
NOM = "Import quotidien des auteurs/rapporteurs de lois (AN)"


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
        ("scrutins", "0008_roleloi"),
        ("votes", "0002_planification_import_votes"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
