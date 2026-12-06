from django.db import migrations

# Entre l'import des scrutins (4h00) et celui des exposés sommaires/votes
# (5h00) : n'a besoin que des Scrutin déjà en base (créés à 4h00), et doit
# tourner AVANT importer_roles_legislatifs_depuis_source (5h30) pour que les
# Loi créées ici le jour même soient déjà disponibles à l'attribution des
# rôles d'auteur/rapporteur du même run quotidien.
HEURE = 4
MINUTE = 30

TACHE = "apps.scrutins.tasks.importer_rattachements_scrutin_dossier_depuis_source"
NOM = "Import quotidien des rattachements scrutin/dossier via voteRef (AN)"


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
        ("scrutins", "0010_planification_import_roles_legislatifs_senat"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(creer_planification, supprimer_planification),
    ]
