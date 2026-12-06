from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0035_planification_import_etapes_lois_senat"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="etapeloi",
            options={
                "ordering": ["loi", "date", "ordre"],
                "verbose_name": "Étape d'un dossier législatif",
                "verbose_name_plural": "Étapes d'un dossier législatif",
            },
        ),
    ]
