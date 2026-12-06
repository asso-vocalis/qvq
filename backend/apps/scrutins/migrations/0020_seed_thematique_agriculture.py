from django.db import migrations

# Thème ajouté après la seed initiale de 0016 (choix collectif du
# 2026-09-09, suite à comparaison avec la classification de civiqo.fr :
# 27 lois de notre base concernent l'agriculture, dont la moitié encore
# non classées faute de thème dédié — volume comparable aux thèmes
# existants). Ordre 12 : juste après "Local / urbanisme" (11), avant le
# filet de sécurité "Autre / non classé" (99).
CODE = "agriculture"
NOM = "Agriculture"
ORDRE = 12


def creer_thematique(apps, schema_editor):
    Thematique = apps.get_model("scrutins", "Thematique")
    Thematique.objects.update_or_create(code=CODE, defaults={"nom": NOM, "ordre": ORDRE})


def supprimer_thematique(apps, schema_editor):
    Thematique = apps.get_model("scrutins", "Thematique")
    Thematique.objects.filter(code=CODE).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0019_seed_mots_cles"),
    ]

    operations = [
        migrations.RunPython(creer_thematique, supprimer_thematique),
    ]
