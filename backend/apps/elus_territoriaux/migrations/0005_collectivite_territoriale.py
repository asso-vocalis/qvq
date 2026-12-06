import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("elus_territoriaux", "0004_planification_import_communes_referentiel"),
    ]

    operations = [
        migrations.CreateModel(
            name="CollectiviteTerritoriale",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "echelon",
                    models.CharField(
                        choices=[
                            ("COMMUNE", "Commune"),
                            ("EPCI", "Intercommunalité (EPCI)"),
                            ("DEPARTEMENT", "Département"),
                            ("REGION", "Région"),
                        ],
                        max_length=11,
                    ),
                ),
                ("nom", models.CharField(max_length=200)),
                ("code_insee_commune", models.CharField(blank=True, max_length=10)),
                ("siren", models.CharField(blank=True, max_length=9)),
                ("adresse_ligne", models.CharField(blank=True, max_length=255)),
                ("adresse_code_postal", models.CharField(blank=True, max_length=10)),
                ("adresse_commune", models.CharField(blank=True, max_length=200)),
                ("telephone", models.CharField(blank=True, max_length=50)),
                ("email", models.EmailField(blank=True, max_length=254)),
                ("site_web", models.URLField(blank=True)),
                ("identifiant_dila", models.CharField(max_length=40, unique=True)),
                ("derniere_vue_le", models.DateField()),
            ],
            options={
                "verbose_name": "Collectivité territoriale",
                "verbose_name_plural": "Collectivités territoriales",
                "ordering": ["echelon", "nom"],
            },
        ),
        migrations.AddField(
            model_name="eluterritorial",
            name="collectivite",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="elus",
                to="elus_territoriaux.collectiviteterritoriale",
            ),
        ),
    ]
