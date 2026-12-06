from django.db import migrations

# Correctif ponctuel (2026-08-11) : les migrations 0006/0007 ne mettaient à
# jour QUE les lignes Parti déjà existantes au moment du `migrate` — tout
# Parti créé après (le cas normal, migrate tournant avant tout import
# Celery) gardait le défaut position_politique=0 pour toujours. Découvert
# via l'échiquier de l'accueil scindé par chambre (apps.site.views.
# AccueilView) : le Sénat et l'UE apparaissaient à tort très centristes.
#
# apps.partis.tasks applique désormais POSITIONS_POLITIQUES_CONNUES à la
# CRÉATION de chaque Parti (voir _appliquer_position_politique_connue) —
# ceci ne corrige que les lignes déjà fausses en base aujourd'hui, copie
# figée (comme 0006/0007) de la table au moment de ce correctif : ne pas
# faire référence à apps.partis.tasks depuis une migration (convention
# Django, l'app peut évoluer indépendamment de l'historique des migrations).
POSITIONS = {
    # Sénat : codes internes non mis à jour depuis leur renommage, jamais
    # couverts par 0006/0007 car ces lignes Parti n'existaient pas encore
    # au moment où ces migrations ont tourné.
    "UMP": 45,
    "CRC": -80,
    "LREM": 10,
    "RTLI": 20,
    "GEST": -55,
    "RDSE": -15,
    "UC": 15,
    # AN, sigles historiques (14e-16e législatures, import fait après 0006) :
    "UDI": 20,
    "RE": 10,
    # Parlement européen : sigles propres à cette source, jamais couverts.
    "LR": 45,
    "PS": -40,
    "Les Écologistes": -55,
    "MODEM": 5,
    "R": 90,  # Reconquête!
    "Place publique": -35,
}


def seed_positions(apps, schema_editor):
    Parti = apps.get_model("partis", "Parti")
    for sigle, position in POSITIONS.items():
        Parti.objects.filter(sigle=sigle).update(position_politique=position)


def revert_positions(apps, schema_editor):
    Parti = apps.get_model("partis", "Parti")
    Parti.objects.filter(sigle__in=POSITIONS.keys()).update(position_politique=0)


class Migration(migrations.Migration):

    dependencies = [
        ("partis", "0009_planification_import_partis_parlement_europeen"),
    ]

    operations = [
        migrations.RunPython(seed_positions, revert_positions),
    ]
