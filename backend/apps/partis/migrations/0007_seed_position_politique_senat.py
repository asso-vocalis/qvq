from django.db import migrations

# Complément à 0006_seed_position_politique, motivé par deux constats faits
# en testant l'import Sénat contre les données réelles
# (ODSEN_HISTOGROUPES.json) :
#
# 1. `Code_du_groupe_politique` est un code interne historique, pas le sigle
#    affiché actuellement — ex. le groupe "Les Républicains" du Sénat porte
#    le code "UMP" (jamais mis à jour depuis le renommage du parti en 2015).
#    Aucune des entrées de 0006 (écrites en pensant aux sigles AN/Sénat
#    "courants") ne couvre ces codes internes.
#
# 2. Même pour les codes qui, eux, correspondent déjà à une entrée de 0006
#    (ex: "SOC", "UC", "RDSE", "NI"), cette entrée ne sert à rien en
#    pratique : 0006 s'exécute au moment du `migrate`, qui a lieu AVANT tout
#    import (Celery ne tourne pas pendant les migrations) — `Parti.objects.
#    filter(sigle=...).update(...)` ne touche donc que des lignes qui
#    n'existent pas encore, sur n'importe quel déploiement, pas seulement
#    celui où ce connecteur a été développé. D'où la nécessité de les
#    répéter ici plutôt que de compter sur 0006 pour les sigles partagés.
#
# Sans ce complément, ces groupes restent au centre (position_politique=0
# par défaut) sur l'histogramme façon hémicycle des fiches scrutin, ce qui
# fausse visuellement leur positionnement. Liste établie à partir des 9
# groupes politiquement actifs constatés au Sénat au moment de l'import (au
# moins un sénateur en exercice) — mêmes échelles que 0006 (-100 = extrême
# gauche, 100 = extrême droite), à ajuster librement via l'admin comme les
# autres.
POSITIONS_SENAT = {
    "UMP": 45,  # Groupe Les Républicains (code interne jamais renommé, cf. AN "LR")
    "LREM": 10,  # Groupe RDPI (code interne jamais renommé, cf. AN "RDPI"/"RE")
    "CRC": -80,  # Groupe CRCE - Kanaky, cf. AN "GDR"/"CRCE-K"
    "GEST": -55,  # Groupe Écologiste - Solidarité et Territoires, cf. AN "EcoS"
    "RTLI": 20,  # Groupe Les Indépendants - République et Territoires
    # Répétés depuis 0006 (voir point 2 ci-dessus) : le code correspond déjà
    # au sigle affiché, mais 0006 seul ne suffit pas à les couvrir.
    "SOC": -40,  # Groupe Socialiste, Écologiste et Républicain
    "UC": 15,  # Groupe Union Centriste
    "RDSE": -15,  # Groupe du RDSE
    "NI": 0,  # Réunion administrative des non-inscrits
}


def seed_positions(apps, schema_editor):
    Parti = apps.get_model("partis", "Parti")
    for sigle, position in POSITIONS_SENAT.items():
        Parti.objects.filter(sigle=sigle).update(position_politique=position)


def revert_positions(apps, schema_editor):
    Parti = apps.get_model("partis", "Parti")
    Parti.objects.filter(sigle__in=POSITIONS_SENAT.keys()).update(position_politique=0)


class Migration(migrations.Migration):

    dependencies = [
        ("partis", "0006_seed_position_politique"),
    ]

    operations = [
        migrations.RunPython(seed_positions, revert_positions),
    ]
