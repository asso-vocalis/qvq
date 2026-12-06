"""
Aligne Elu.departement_nom des lignes déjà en base sur les libellés des
contours de circonscriptions du Pacifique importés depuis OpenStreetMap
(voir apps.elus.tasks._ALIAS_DEPARTEMENT), comme 0012 pour La Réunion et les
Alpes-de-Haute-Provence : la normalisation à l'import ne corrige que les élus
réimportés, jamais les ancien·nes élu·es.

Alias recopiés plutôt qu'importés, comme dans 0012 : une migration doit
rester rejouable telle quelle même si le code applicatif évolue ensuite.
"""

from django.db import migrations

ALIAS = {
    "Polynésie Française": "Polynésie française",
    "Iles Wallis et Futuna": "Wallis-et-Futuna",
}


def normaliser(apps, schema_editor):
    Elu = apps.get_model("elus", "Elu")
    for ancien, nouveau in ALIAS.items():
        Elu.objects.filter(departement_nom=ancien).update(departement_nom=nouveau)


class Migration(migrations.Migration):
    dependencies = [
        ("elus", "0013_departement_anciens_elus"),
    ]

    # Pas de retour arrière, comme 0012 : l'ancien libellé cassait seulement
    # le rapprochement.
    operations = [
        migrations.RunPython(normaliser, migrations.RunPython.noop),
    ]
