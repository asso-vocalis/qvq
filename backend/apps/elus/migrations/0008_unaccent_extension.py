from django.contrib.postgres.operations import UnaccentExtension
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("elus", "0007_backfill_mandat_en_cours"),
    ]

    operations = [
        # Nécessaire pour que le lookup `champ__unaccent` (recherche
        # insensible aux accents, voir apps.site.views) fonctionne : sans
        # cette extension, PostgreSQL n'a pas la fonction SQL `unaccent()`
        # utilisée en coulisses par ce lookup. Contrairement à PostGIS
        # (apps.circonscriptions), `unaccent` est une extension "trusted"
        # (PostgreSQL 13+) : pas besoin du rôle superuser `postgres`, le rôle
        # applicatif `qvq` peut la créer lui-même (vérifié empiriquement).
        UnaccentExtension(),
    ]
