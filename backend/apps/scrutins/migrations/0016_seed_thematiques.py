from django.db import migrations

# Liste de départ validée collectivement le 2026-09-09 (voir apps.scrutins.
# tasks.REGLES_THEMATIQUES pour les règles de mots-clés associées à chaque
# code) : dégagée d'un échantillon réel de 40 titres de `Loi` sur les 1068 en
# base à l'époque. "À affiner plus tard si besoin" — pas figée, mais c'est le
# point de départ assumé plutôt qu'une taxonomie plus fine dès le départ.
# (code, nom, ordre d'affichage)
THEMATIQUES = [
    ("finances-budget", "Finances / budget", 1),
    ("securite-defense", "Sécurité / défense", 2),
    ("justice-droit-penal", "Justice / droit pénal", 3),
    ("social-sante-famille", "Social / santé / famille", 4),
    ("travail-emploi", "Travail / emploi", 5),
    ("education", "Éducation", 6),
    ("environnement-mobilites", "Environnement / mobilités", 7),
    ("numerique", "Numérique", 8),
    ("international-diplomatie", "International / diplomatie", 9),
    ("institutions-procedure", "Institutions / procédure parlementaire", 10),
    ("local-urbanisme", "Local / urbanisme", 11),
    # Filet de sécurité pour tout titre qu'aucune règle de mots-clés ne capture
    # (voir assigner_thematiques_lois) : toujours en dernier à l'affichage.
    ("autre-non-classe", "Autre / non classé", 99),
]


def seed_thematiques(apps, schema_editor):
    Thematique = apps.get_model("scrutins", "Thematique")
    for code, nom, ordre in THEMATIQUES:
        Thematique.objects.update_or_create(code=code, defaults={"nom": nom, "ordre": ordre})


def supprimer_thematiques(apps, schema_editor):
    Thematique = apps.get_model("scrutins", "Thematique")
    Thematique.objects.filter(code__in=[code for code, _, _ in THEMATIQUES]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0015_thematique_loi_thematiques"),
    ]

    operations = [
        migrations.RunPython(seed_thematiques, supprimer_thematiques),
    ]
