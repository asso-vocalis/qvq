from django.db import migrations

# Django crée automatiquement, pour tout CharField unique sous PostgreSQL, un
# second index "..._like" (varchar_pattern_ops) qui ne sert qu'aux recherches
# LIKE 'préfixe%' (startswith/contains). Aucune requête du projet ne fait ce
# type de recherche sur EluTerritorial.slug ni EluTerritorial.identifiant_source
# (vérifié dans le code le 2026-10-11 : seules des égalités exactes, servies
# par l'index unique "..._key" qui reste en place) ; ces deux index pesaient
# ~117 Mo et ralentissaient l'import des élus territoriaux (plusieurs
# centaines de milliers de lignes). Les noms sont ceux que Django calcule de
# façon déterministe à partir de la table et de la colonne.
INDEX = {
    "elus_territoriaux_eluterritorial_slug_7f18f481_like": "slug",
    "elus_territoriaux_eluter_identifiant_source_affd42c6_like": "identifiant_source",
}


class Migration(migrations.Migration):

    dependencies = [
        ("elus_territoriaux", "0008_alter_collectiviteterritoriale_siren"),
    ]

    operations = [
        migrations.RunSQL(
            sql=f'DROP INDEX IF EXISTS "{nom}"',
            reverse_sql=(
                f'CREATE INDEX IF NOT EXISTS "{nom}" ON "elus_territoriaux_eluterritorial" '
                f'("{colonne}" varchar_pattern_ops)'
            ),
        )
        for nom, colonne in INDEX.items()
    ]
