from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("elus_territoriaux", "0007_planification_import_collectivites_territoriales"),
    ]

    operations = [
        migrations.AlterField(
            model_name="collectiviteterritoriale",
            name="siren",
            field=models.CharField(blank=True, max_length=14),
        ),
    ]
