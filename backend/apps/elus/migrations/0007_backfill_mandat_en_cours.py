from django.db import migrations

# Rétro-remplissage ponctuel pour les élus déjà en base au moment où
# mandat_en_cours a été ajouté (0006) : heuristique date_fin_mandat IS NULL,
# la même ambiguïté que ce nouveau champ cherche justement à éviter pour les
# imports futurs (voir Elu.mandat_en_cours) mais la seule information dont on
# dispose rétroactivement sans retélécharger/rejouer tout l'historique
# d'import. Best-effort assumé : les vrais élus actuellement en mandat se
# retrouveront correctement remis à True au prochain import quotidien
# (importer_elus_depuis_source/importer_elus_depuis_senat, tous deux en
# update_or_create) ; un ancien élu resté incorrectement à True par cette
# heuristique (ex: ancien sénateur "à la volée" sans ligne ODSEN_ELUSEN
# exploitable) ne s'auto-corrigera pas, faute de tâche qui le revisite
# — à corriger manuellement via l'admin si constaté.
def backfill_mandat_en_cours(apps, schema_editor):
    Elu = apps.get_model("elus", "Elu")
    Elu.objects.filter(date_fin_mandat__isnull=True).update(mandat_en_cours=True)
    Elu.objects.filter(date_fin_mandat__isnull=False).update(mandat_en_cours=False)


def revert_backfill(apps, schema_editor):
    Elu = apps.get_model("elus", "Elu")
    Elu.objects.update(mandat_en_cours=False)


class Migration(migrations.Migration):

    dependencies = [
        ("elus", "0006_mandat_en_cours"),
    ]

    operations = [
        migrations.RunPython(backfill_mandat_en_cours, revert_backfill),
    ]
