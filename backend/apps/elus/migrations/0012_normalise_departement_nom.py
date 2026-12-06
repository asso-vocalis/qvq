"""
Aligne Elu.departement_nom des lignes déjà en base sur les libellés du jeu de
contours de circonscriptions (voir apps.elus.tasks._ALIAS_DEPARTEMENT) : la
normalisation à l'import ne corrige que les élus réimportés, or les ancien·nes
député·es et sénateur·ices (législatures/sessions antérieures, import à la
volée par les votes) ne le sont jamais.

Les alias sont recopiés ici plutôt qu'importés depuis apps.elus.tasks : une
migration doit rester rejouable telle quelle même si le code applicatif
évolue ensuite.
"""

from django.db import migrations

ALIAS = {
    "Réunion": "La Réunion",
    "Alpes de Haute-Provence": "Alpes-de-Haute-Provence",
}


def normaliser(apps, schema_editor):
    Elu = apps.get_model("elus", "Elu")
    for ancien, nouveau in ALIAS.items():
        Elu.objects.filter(departement_nom=ancien).update(departement_nom=nouveau)


class Migration(migrations.Migration):
    dependencies = [
        ("elus", "0011_renomme_chambre_pe_en_ue"),
    ]

    # Pas de retour arrière : l'ancien libellé n'apportait rien (il cassait
    # seulement le rapprochement), inutile de le restaurer.
    operations = [
        migrations.RunPython(normaliser, migrations.RunPython.noop),
    ]
