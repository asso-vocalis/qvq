"""
Colonnes dénormalisées du parti majoritaire, pour colorer les contours des
circonscriptions sans jointure spatiale à chaque tuile affichée (mesuré à 1,69 s
pour les 539 circonscriptions à l'échelle nationale).

Renumérotée en 0005 au moment du rebase sur main : nos colonnes et les tables
« Français de l'étranger » avaient chacune leur `0002`, ce qui laissait deux
feuilles dans le graphe (Django refusait de migrer). Les colonnes ajoutées
n'ont aucun rapport avec ces tables, l'ordre ne change donc rien au résultat.
Chaînée sur `0004_francais_etranger` plutôt que sur `0001_initial`, pour que le
graphe reste linéaire.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("circonscriptions", "0004_francais_etranger"),
    ]

    operations = [
        migrations.AddField(
            model_name="circonscription",
            name="parti_code",
            field=models.CharField(blank=True, max_length=20),
        ),
        migrations.AddField(
            model_name="circonscription",
            name="parti_couleur",
            field=models.CharField(blank=True, max_length=7),
        ),
        migrations.AddField(
            model_name="circonscription",
            name="parti_sieges",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="circonscription",
            name="sieges_total",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
    ]
