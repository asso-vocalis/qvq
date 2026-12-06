from django.db import migrations, models
from django.utils.text import slugify

# Même formule que EluTerritorial.save() / apps.elus_territoriaux.tasks._slug
# (voir leurs commentaires) : suffixe tiré de identifiant_source (déjà
# unique) plutôt qu'un suffixe incrémental testé en base, pour rester en
# O(1) par ligne sur une table qui peut compter plusieurs centaines de
# milliers de conseillers municipaux.
TAILLE_LOT = 5000


def backfill_slugs(apps, schema_editor):
    EluTerritorial = apps.get_model("elus_territoriaux", "EluTerritorial")
    lot = []
    for elu in EluTerritorial.objects.filter(slug__isnull=True).iterator(chunk_size=TAILLE_LOT):
        elu.slug = f"{slugify(f'{elu.prenom}-{elu.nom}')}-{elu.identifiant_source[:10]}"
        lot.append(elu)
        if len(lot) >= TAILLE_LOT:
            EluTerritorial.objects.bulk_update(lot, ["slug"], batch_size=TAILLE_LOT)
            lot = []
    if lot:
        EluTerritorial.objects.bulk_update(lot, ["slug"], batch_size=TAILLE_LOT)


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("elus_territoriaux", "0005_collectivite_territoriale"),
    ]

    operations = [
        # Étape 1/3 : ajout nullable — un unique=True + null=True simultané
        # est sans risque sous PostgreSQL (les NULL ne sont jamais
        # considérés égaux entre eux pour une contrainte unique).
        migrations.AddField(
            model_name="eluterritorial",
            name="slug",
            field=models.SlugField(blank=True, max_length=200, null=True, unique=True),
        ),
        # Étape 2/3 : backfill de toutes les lignes existantes.
        migrations.RunPython(backfill_slugs, noop),
        # Étape 3/3 : retire null=True pour matcher EluTerritorial.slug
        # (les imports RNE et EluTerritorial.save() fournissent désormais
        # toujours une valeur, voir apps.elus_territoriaux.tasks._slug).
        migrations.AlterField(
            model_name="eluterritorial",
            name="slug",
            field=models.SlugField(blank=True, max_length=200, unique=True),
        ),
    ]
