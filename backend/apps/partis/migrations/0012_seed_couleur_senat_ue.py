from django.db import migrations

# Correctif ponctuel (2026-08-11), même cause que 0010/0011 : plusieurs
# sigles Sénat/UE n'ont jamais reçu de couleur officielle (leur source ne
# fournit aucune couleur, laissés au gris #CCCCCC par défaut) — copie figée
# (ne référence pas apps.partis.tasks, convention Django) des couleurs déjà
# réutilisées désormais à la création via COULEURS_CONNUES. Réutilise la
# vraie couleur officielle déjà en base côté AN pour la même famille
# politique réelle, jamais une couleur inventée.
COULEURS = {
    "UMP": "#4565AD",  # Sénat, cf. AN "LR"
    "LREM": "#61468F",  # Sénat, cf. AN "RE"
    "CRC": "#830E21",  # Sénat, cf. AN "GDR"
    "GEST": "#77AA79",  # Sénat, cf. AN "EcoS"
    "LFI": "#C00D0D",  # UE, cf. AN "LFI-NFP"
    "Les Écologistes": "#77AA79",  # UE, cf. AN "EcoS"
    "PS": "#F5B4CE",  # UE, cf. AN "SOC"
    "R": "#3367A7",  # UE (Reconquête!), cf. AN "UDR"
    "UDI": "#94B7E1",  # UE, cf. AN "UDI-AGIR"
}


def seed_couleurs(apps, schema_editor):
    Parti = apps.get_model("partis", "Parti")
    for sigle, couleur in COULEURS.items():
        Parti.objects.filter(sigle=sigle).update(couleur=couleur)


def revert_couleurs(apps, schema_editor):
    Parti = apps.get_model("partis", "Parti")
    Parti.objects.filter(sigle__in=COULEURS.keys()).update(couleur="#CCCCCC")


class Migration(migrations.Migration):

    dependencies = [
        ("partis", "0011_fixe_position_politique_lfi_ue"),
    ]

    operations = [
        migrations.RunPython(seed_couleurs, revert_couleurs),
    ]
