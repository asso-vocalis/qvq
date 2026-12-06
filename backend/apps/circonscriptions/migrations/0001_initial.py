import django.contrib.gis.db.models.fields
from django.contrib.postgres.operations import CreateExtension
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        # Nécessaire avant toute création de champ géométrique : l'extension
        # PostGIS n'est pas activée par défaut sur une base PostgreSQL neuve,
        # même avec l'image postgis/postgis (elle installe l'extension, ne
        # l'active pas automatiquement sur la base applicative "qvq").
        CreateExtension("postgis"),
        migrations.CreateModel(
            name="Circonscription",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("code", models.CharField(max_length=6, unique=True)),
                ("departement_code", models.CharField(max_length=3)),
                ("departement_nom", models.CharField(max_length=100)),
                ("numero", models.PositiveSmallIntegerField()),
                (
                    "geometrie",
                    django.contrib.gis.db.models.fields.MultiPolygonField(srid=4326),
                ),
            ],
            options={
                "verbose_name": "Circonscription",
                "verbose_name_plural": "Circonscriptions",
                "ordering": ["departement_nom", "numero"],
            },
        ),
    ]
