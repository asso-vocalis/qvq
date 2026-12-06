from django.db import migrations

# Score gauche-droite (-100 = extrême gauche, 0 = centre, 100 = extrême droite)
# des groupes parlementaires connus, Assemblée nationale (16e et 17e
# législatures, sigles `libelleAbrege` de la source open data AN — voir
# apps/partis/tasks.py) et Sénat. Classement politique usuel, pas une donnée
# de la source open data (aucune n'en fournit) : à ajuster librement via
# l'admin (Parti.position_politique), ceci ne sert qu'à ne pas partir d'un
# hémicycle plat (tout à 0) pour les partis déjà connus en base.
POSITIONS = {
    # Gauche
    "LFI-NUPES": -90,
    "LFI-NFP": -90,
    "LFI": -90,
    "GDR-NUPES": -80,
    "GDR": -80,
    "PCF": -80,
    "CRCE-K": -80,
    "EcoS": -55,
    "ECOLO-NUPES": -55,
    "ECOLO": -55,
    "EELV": -55,
    "SOC": -40,
    "PS": -40,
    "SER": -40,
    "RDSE": -15,
    "LIOT": -5,
    # Centre
    "Dem": 5,
    "MoDem": 5,
    "RDPI": 10,
    "RE": 10,
    "EPR": 10,
    "REN": 10,
    "HOR": 15,
    "Horizons": 15,
    "UC": 15,
    "UDI": 20,
    # Droite
    "LR": 45,
    "DR": 45,
    "RN": 85,
    "UDR": 90,
    "Reconquête": 90,
    # Non inscrit : pas de groupe, donc pas de position tranchée — laissé au centre.
    "NI": 0,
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
        ("partis", "0005_parti_position_politique"),
    ]

    operations = [
        migrations.RunPython(seed_positions, revert_positions),
    ]
