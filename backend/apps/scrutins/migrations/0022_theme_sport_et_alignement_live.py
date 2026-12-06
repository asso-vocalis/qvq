from django.db import migrations

# Rattrapage d'un ensemble de modifications faites directement depuis l'admin
# en production entre le 2026-09-09 et le 2026-09-10 (Thematique/MotCle sont
# volontairement éditables sans déploiement, voir MotCle) : le thème "Sport"
# (ajouté par l'utilisateur), un renommage de deux thématiques, une
# recapitalisation des noms, et plusieurs mots-clés complémentaires. Reprise
# ici pour que la base reste reproductible sur un nouvel environnement (voir
# CLAUDE.md, "Migrations") : sans cette migration, un nouvel environnement
# n'aurait ni le thème Sport ni ces mots-clés.
#
# Inclut aussi la correction de collisions de sous-chaîne découvertes en
# vérifiant les nouveaux mots-clés contre l'ensemble des lois (même défaut
# que "sécurité"/"sécurité sociale" documenté dans MotCle) :
# - "sport" matchait "transport" (17 lois de transport mal classées)
# - "Culture" matchait "agriculture"/"cultures" (8 lois d'agriculture)
# - "traité" matchait "retraités"
# - "soins" matchait "besoins" (éducatifs)
# - "emploi" matchait "réemploi"
# Corrigées en ajoutant un caractère de contexte (espace/apostrophe/mot
# complet) plutôt qu'en cherchant le mot seul.

RENOMMAGES_CODE = {
    # (ancien_code): nouveau_code — même thématique, juste un code plus
    # descriptif ; le nom associé est mis à jour séparément (THEMATIQUES).
    "education": "education-culture",
    "travail-emploi": "travail-economie-emploi",
}

# (code, nom, ordre) — état complet cible, y compris les thématiques dont
# seule la capitalisation du nom a changé (ex: "Finances / budget" ->
# "Finances / Budget"). Appliqué par code, donc après RENOMMAGES_CODE.
THEMATIQUES = [
    ("finances-budget", "Finances / Budget", 1),
    ("securite-defense", "Sécurité / Défense", 2),
    ("justice-droit-penal", "Justice / droit pénal", 3),
    ("social-sante-famille", "Social / Santé / Famille", 4),
    ("travail-economie-emploi", "Travail / Economie / Emploi", 5),
    ("education-culture", "Éducation / Sport / Culture", 6),
    ("environnement-mobilites", "Environnement / Mobilités", 7),
    ("numerique", "Numérique", 8),
    ("international-diplomatie", "International / Diplomatie", 9),
    ("institutions-procedure", "Institutions / Procédure Parlementaire", 10),
    ("local-urbanisme", "Local / Urbanisme", 11),
]

# Noms précédents (avant cette migration) des thématiques listées ci-dessus,
# pour la réversibilité de RunPython — clés par code *final* (ex:
# "education-culture", pas l'ancien "education") puisque restaurer_noms
# s'exécute avant annuler_renommage_codes lors d'un reverse.
THEMATIQUES_NOMS_PRECEDENTS = {
    "finances-budget": "Finances / budget",
    "securite-defense": "Sécurité / défense",
    "justice-droit-penal": "Justice / droit pénal",
    "social-sante-famille": "Social / santé / famille",
    "travail-economie-emploi": "Travail / emploi",
    "education-culture": "Éducation",
    "environnement-mobilites": "Environnement / mobilités",
    "numerique": "Numérique",
    "international-diplomatie": "International / diplomatie",
    "institutions-procedure": "Institutions / procédure parlementaire",
    "local-urbanisme": "Local / urbanisme",
}

# Mots-clés purement ajoutés (aucun ne remplace un mot-clé existant) —
# {code_thematique: [mots]}. Mêmes précautions anti-faux-positif que 0021 :
# vérifiés contre l'ensemble des lois, pas seulement les non-classées.
MOTS_CLES_AJOUTS = {
    "finances-budget": ["commande publique", "finances publiques", "tva"],
    "securite-defense": [
        "immigration", "ministère de l'intérieur", "sécurité routière",
        "vidéoprotection",
    ],
    "justice-droit-penal": [
        "harcèlement", "narcotrafic", "violences conjugales",
        "violences intrafamiliales", "violences sexuelles",
    ],
    "social-sante-famille": [
        "aide à mourir", "avortement", "enfance", "enfant", "fin de vie",
        "hospitali", "mineur", "parentalité", "sanitaire", "épidémie",
        # Sport (thème ajouté le 2026-09-10) : "sport" seul évité, sous-chaîne
        # de "transport" (voir MOTS_CLES_RENOMMAGES pour le détail).
        " sport", "soins palliatifs",
    ],
    "travail-economie-emploi": [
        "Industrie", "Nationalisation", "opérateurs économiques",
        "vie économique",
        # "emploi" seul évité, sous-chaîne de "réemploi" (voir
        # MOTS_CLES_SUPPRESSIONS) : décliné en variantes qui exigent un
        # séparateur (espace/apostrophe) avant "emploi".
        " emploi", "'emploi", "’emploi",
    ],
    "education-culture": [
        # Sport (thème ajouté le 2026-09-10)
        " sport", "olympique", "paralympique",
        # Culture : "Culture" seul évité, sous-chaîne de "agriculture"/
        # "cultures" (végétales) — décliné en "culturel" (couvre
        # culturel/culturelle/culturels/culturelles) + une expression précise
        # pour l'unique loi dont le titre commence par "Culture : ...".
        "culturel", "culture : liberté",
        "harcèlement scolaire", "étudiant",
    ],
    "environnement-mobilites": [
        "Industrie verte", "RATP", "maltraitance animal", "montagne",
    ],
    "numerique": ["audiovisuel public"],
    "international-diplomatie": [
        "Calédonie", "Kazakhstan", "afric", "algérie", "géorgie",
        "procédure de ratification", "ratification de l'accord",
        "ratification de la convention", "ratification de la résolution",
        "ratification de l’accord", "ratification du protocole",
        "ratification du traité",
    ],
    "institutions-procedure": [
        "Parlement européen", "Pouvoirs publics", "principes de la République",
    ],
    "local-urbanisme": [
        "Aménagement", "bailleur", "collectivité", "déchets", "locale",
        "loyer", "montagne", "tourisme",
    ],
    "agriculture": [
        # Thématique créée par 0020 sans mots-clés associés à l'époque.
        "agricole", "agriculteur", "agriculture", "pêche maritime",
    ],
}

# Mots-clés renommés (le mot précédent matchait par accident un mot plus
# long non lié au thème — voir le commentaire en tête de fichier) :
# {code_thematique: {ancien_mot: nouveau_mot}}.
MOTS_CLES_RENOMMAGES = {
    "international-diplomatie": {"traité": " traité"},  # matchait "retraités"
    "social-sante-famille": {"soins": " soins"},  # matchait "besoins"
}

# Mots-clés supprimés sans remplacement direct (remplacés par des expressions
# plus précises déjà listées dans MOTS_CLES_AJOUTS) :
# {code_thematique: [mots]}.
MOTS_CLES_SUPPRESSIONS = {
    "international-diplomatie": ["ratification"],  # -> les 6 "ratification de/du ..." ci-dessus
    "travail-economie-emploi": ["emploi"],  # -> " emploi"/"'emploi"/"’emploi" ci-dessus
}


def renommer_codes(apps, schema_editor):
    Thematique = apps.get_model("scrutins", "Thematique")
    for ancien, nouveau in RENOMMAGES_CODE.items():
        Thematique.objects.filter(code=ancien).update(code=nouveau)


def annuler_renommage_codes(apps, schema_editor):
    Thematique = apps.get_model("scrutins", "Thematique")
    for ancien, nouveau in RENOMMAGES_CODE.items():
        Thematique.objects.filter(code=nouveau).update(code=ancien)


def appliquer_noms(apps, schema_editor):
    Thematique = apps.get_model("scrutins", "Thematique")
    for code, nom, ordre in THEMATIQUES:
        Thematique.objects.update_or_create(code=code, defaults={"nom": nom, "ordre": ordre})


def restaurer_noms(apps, schema_editor):
    Thematique = apps.get_model("scrutins", "Thematique")
    for code, nom_precedent in THEMATIQUES_NOMS_PRECEDENTS.items():
        Thematique.objects.filter(code=code).update(nom=nom_precedent)


def ajouter_mots_cles(apps, schema_editor):
    Thematique = apps.get_model("scrutins", "Thematique")
    MotCle = apps.get_model("scrutins", "MotCle")
    for code, mots in MOTS_CLES_AJOUTS.items():
        thematique = Thematique.objects.filter(code=code).first()
        if thematique is None:
            continue
        MotCle.objects.bulk_create(
            [MotCle(thematique=thematique, mot=mot) for mot in mots],
            ignore_conflicts=True,
        )


def supprimer_mots_cles_ajoutes(apps, schema_editor):
    MotCle = apps.get_model("scrutins", "MotCle")
    for code, mots in MOTS_CLES_AJOUTS.items():
        MotCle.objects.filter(thematique__code=code, mot__in=mots).delete()


def renommer_mots_cles(apps, schema_editor):
    MotCle = apps.get_model("scrutins", "MotCle")
    for code, renommages in MOTS_CLES_RENOMMAGES.items():
        for ancien, nouveau in renommages.items():
            MotCle.objects.filter(thematique__code=code, mot=ancien).update(mot=nouveau)


def annuler_renommage_mots_cles(apps, schema_editor):
    MotCle = apps.get_model("scrutins", "MotCle")
    for code, renommages in MOTS_CLES_RENOMMAGES.items():
        for ancien, nouveau in renommages.items():
            MotCle.objects.filter(thematique__code=code, mot=nouveau).update(mot=ancien)


def supprimer_mots_cles(apps, schema_editor):
    MotCle = apps.get_model("scrutins", "MotCle")
    for code, mots in MOTS_CLES_SUPPRESSIONS.items():
        MotCle.objects.filter(thematique__code=code, mot__in=mots).delete()


def restaurer_mots_cles(apps, schema_editor):
    Thematique = apps.get_model("scrutins", "Thematique")
    MotCle = apps.get_model("scrutins", "MotCle")
    for code, mots in MOTS_CLES_SUPPRESSIONS.items():
        thematique = Thematique.objects.filter(code=code).first()
        if thematique is None:
            continue
        MotCle.objects.bulk_create(
            [MotCle(thematique=thematique, mot=mot) for mot in mots],
            ignore_conflicts=True,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0021_ajoute_mots_cles_manquants"),
    ]

    operations = [
        migrations.RunPython(renommer_codes, annuler_renommage_codes),
        migrations.RunPython(appliquer_noms, restaurer_noms),
        migrations.RunPython(ajouter_mots_cles, supprimer_mots_cles_ajoutes),
        migrations.RunPython(renommer_mots_cles, annuler_renommage_mots_cles),
        migrations.RunPython(supprimer_mots_cles, restaurer_mots_cles),
    ]
