from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0032_url_source_scrutins_pe"),
    ]

    operations = [
        migrations.AddField(
            model_name="loi",
            name="synthese",
            field=models.TextField(blank=True),
        ),
    ]
