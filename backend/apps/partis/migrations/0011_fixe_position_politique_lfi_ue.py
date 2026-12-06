from django.db import migrations

# Correctif de suivi à 0010_seed_position_politique_ue_et_correctifs.py :
# "LFI" (Parlement européen) avait été oublié de la liste 0010 par erreur —
# supposé à tort déjà couvert par 0006 (qui porte bien "LFI": -90), mais
# cette ligne Parti UE a été créée après coup, même bug de timing que les
# autres (voir 0010 pour l'explication complète). Repéré en vérifiant
# l'échiquier de l'accueil juste après le déploiement de 0010.
POSITIONS = {
    "LFI": -90,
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
        ("partis", "0010_seed_position_politique_ue_et_correctifs"),
    ]

    operations = [
        migrations.RunPython(seed_positions, revert_positions),
    ]
