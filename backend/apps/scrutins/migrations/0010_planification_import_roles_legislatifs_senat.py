from django.db import migrations

# 30 min après l'import des votes Sénat (apps.votes, 8h00) : cette tâche n'a
# besoin que des Elu(chambre="SENAT") et Loi(chambre="SENAT") déjà en base
# (créés respectivement à 6h00 et 7h00), pas des votes eux-mêmes — mais on la
# place après l'ensemble du pipeline Sénat plutôt qu'entre deux étapes, même
# raisonnement que importer_roles_legislatifs_depuis_source (AN) : éviter de
# faire concurrence à importer_votes_depuis_senat pour la bande passante vers
# senat.fr.
HEURE = 8
MINUTE = 30

TACHE = "apps.scrutins.tasks.importer_roles_legislatifs_depuis_senat"
NOM = "Import quotidien des auteurs/rapporteurs de lois (Sénat)"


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
        ("scrutins", "0009_planification_import_roles_legislatifs"),
        ("votes", "0003_planification_import_votes_senat"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
