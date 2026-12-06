from django.db import migrations

# Reprise figée du dict REGLES_THEMATIQUES qui vivait jusqu'ici dans
# apps.scrutins.tasks (voir la migration 0016_seed_thematiques pour le même
# principe côté Thematique) : à partir d'ici, la base (MotCle) est la seule
# source de vérité, ce dict n'existe plus dans tasks.py — modifiable depuis
# l'admin sans déploiement (choix collectif du 2026-09-09).
# {code_thematique: [mots-clés]}
MOTS_CLES = {
    "finances-budget": [
        "loi de finances", "budget", "financement de la sécurité sociale",
        "fiscal", "fiscalité", "impôt", "taxe", "dette publique",
    ],
    "securite-defense": [
        # "sécurité" seul évité volontairement : sous-chaîne de "sécurité
        # sociale"/"insécurité routière", qui n'ont rien à voir avec ce thème
        # (constaté sur l'échantillon réel : ~25 lois de financement de la
        # sécurité sociale se retrouvaient à tort taguées "Sécurité / défense").
        "sécurité globale", "sécurité intérieure", "sécurité civile",
        "ordre public", "cybersécurité", "défense", "militaire", "armées",
        "antiterroriste", "terrorisme", "rétention administrative", "police",
        "gendarmerie", "renseignement",
    ],
    "justice-droit-penal": [
        "justice", "pénal", "peine", "prison", "magistrat", "détention",
        "procédure pénale", "délit", "crime", "judiciaire",
    ],
    "social-sante-famille": [
        "santé", "social", "famille", "bioéthique", "vaccination", "handicap",
        "retraite", "hôpital", "assurance maladie", "prestations familiales",
    ],
    "travail-emploi": [
        "travail", "emploi", "chômage", "salarié", "syndical", "assurance chômage",
        "fonction publique",
    ],
    "education": [
        "éducation", "école", "enseignement", "université", "scolaire", "élève",
    ],
    "environnement-mobilites": [
        "environnement", "climat", "écologi", "mobilité", "transport",
        # "énerg" (racine) plutôt que "énergie" : couvre aussi "énergétique"/
        # "énergies", qui ne contiennent pas la sous-chaîne "énergie" telle quelle.
        "énerg", "nucléaire", "biodiversité",
    ],
    "numerique": [
        "numérique", "internet", "données personnelles", "intelligence artificielle", "cyber",
    ],
    "international-diplomatie": [
        "ouïghour", "arméni", "international", "diplomat", "traité",
        "convention internationale", "accord avec", "ratification",
        "convention", "protocole",
    ],
    "institutions-procedure": [
        "motion de censure", "constitution", "règlement de l'assemblée",
        "référendum", "immunité parlementaire", "responsabilité du gouvernement",
        "élection", "scrutin", "parlementaire",
    ],
    "local-urbanisme": [
        "urbanisme", "plan local d'urbanisme", "plui", "commune",
        "collectivité territoriale", "logement", "intercommunalité",
    ],
}


def seed_mots_cles(apps, schema_editor):
    Thematique = apps.get_model("scrutins", "Thematique")
    MotCle = apps.get_model("scrutins", "MotCle")
    for code, mots in MOTS_CLES.items():
        thematique = Thematique.objects.filter(code=code).first()
        if thematique is None:
            continue
        MotCle.objects.bulk_create(
            [MotCle(thematique=thematique, mot=mot) for mot in mots],
            ignore_conflicts=True,
        )


def supprimer_mots_cles(apps, schema_editor):
    MotCle = apps.get_model("scrutins", "MotCle")
    tous_les_mots = {mot for mots in MOTS_CLES.values() for mot in mots}
    MotCle.objects.filter(mot__in=tous_les_mots).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0018_motcle"),
    ]

    operations = [
        migrations.RunPython(seed_mots_cles, supprimer_mots_cles),
    ]
