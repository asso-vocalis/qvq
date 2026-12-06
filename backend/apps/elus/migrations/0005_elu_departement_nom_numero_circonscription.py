from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("elus", "0004_planification_import_elus_senat"),
    ]

    operations = [
        migrations.AddField(
            model_name="elu",
            name="departement_nom",
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name="elu",
            name="numero_circonscription",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
    ]
