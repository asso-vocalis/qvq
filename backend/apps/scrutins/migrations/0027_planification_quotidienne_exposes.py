from django.db import migrations
from django.utils import timezone

# L'import des exposés sommaires passe d'hebdomadaire (0006, dimanche 5h00) à
# quotidien : un exposé ne change jamais après dépôt, mais un scrutin du jour
# attendait jusqu'à 7 jours son résumé ; la tâche ne traite que les scrutins
# encore sans exposé, une exécution quotidienne reste donc légère.
# 5h40 plutôt que 5h00 : à 5h00 tourne importer_votes_depuis_source, qui
# télécharge aussi depuis data.assemblee-nationale.fr — l'échec du 2026-10-04
# (429 "Too many connections") est tombé sur ce créneau partagé. 5h40 suit la
# fin de toute la chaîne AN (rôles législatifs à 5h30, quelques secondes) et
# précède le pipeline Sénat (6h00, autre serveur).
HEURE_EXPOSES = 5
MINUTE_EXPOSES = 40
TACHE_EXPOSES = "apps.scrutins.tasks.importer_exposes_sommaires_depuis_source"
NOM_EXPOSES = "Import quotidien des exposés sommaires d'amendements (AN)"

# Planification d'origine (0006), restaurée au retour arrière.
NOM_EXPOSES_HEBDO = "Import hebdomadaire des exposés sommaires d'amendements (AN)"


def _planifier(apps, nom, heure, minute, jour_semaine):
    CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    crontab, _ = CrontabSchedule.objects.get_or_create(
        minute=str(minute),
        hour=str(heure),
        day_of_week=jour_semaine,
        day_of_month="*",
        month_of_year="*",
        timezone="Europe/Paris",
    )
    PeriodicTask.objects.filter(task=TACHE_EXPOSES).update(name=nom, crontab=crontab)
    # update() court-circuite save() : sans ce marqueur, le DatabaseScheduler
    # de Beat ne relirait pas les planifications avant son prochain
    # redémarrage.
    PeriodicTasks = apps.get_model("django_celery_beat", "PeriodicTasks")
    PeriodicTasks.objects.update_or_create(ident=1, defaults={"last_update": timezone.now()})


def planifier_quotidien(apps, schema_editor):
    _planifier(apps, NOM_EXPOSES, HEURE_EXPOSES, MINUTE_EXPOSES, "*")


def planifier_hebdomadaire(apps, schema_editor):
    _planifier(apps, NOM_EXPOSES_HEBDO, 5, 0, "0")


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0026_scrutin_type_scrutin"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(planifier_quotidien, planifier_hebdomadaire),
    ]
