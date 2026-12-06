from django.db import migrations

# Complément de mots-clés suite à l'analyse des 355 lois encore classées
# "Autre / non classé" le 2026-09-10 (~1/3 des lois en base à cette date) :
# mots-clés dégagés des titres réels, vérifiés un par un contre l'ensemble
# des lois (pas seulement les non-classées) pour écarter les faux positifs
# du type "sécurité"/"sécurité sociale" déjà rencontré (voir 0019). Ne vise
# pas à ramener "Autre / non classé" à zéro : beaucoup de titres restants
# sont des textes ponctuels (hommages, résolutions symboliques...) pour
# lesquels "Autre" reste la classification honnête.
# {code_thematique: [mots-clés]}
MOTS_CLES = {
    "international-diplomatie": [
        "accord commercial", "accord économique", "accord-cadre",
        "partenariat stratégique", "mercosur", "ceta", "ukraine", "russie",
        "génocide", "ingérence", "frontex",
    ],
    "institutions-procedure": [
        "électoral",
    ],
    "securite-defense": [
        # Complète "terrorisme" déjà présent (0019) : "terroriste" n'en est
        # pas une sous-chaîne ("organisations terroristes" ne matchait pas).
        "terroriste",
    ],
    "local-urbanisme": [
        "outre-mer", "outre mer", "mayotte", "élu local", "élus locaux",
    ],
    "social-sante-famille": [
        "covid", "infirmier", "sage-femme", "médicament", "fausse couche",
    ],
    "justice-droit-penal": [
        "fraude", "criminalité", "dopage", "stupéfiants", "lanceur",
    ],
    "numerique": [
        "influenceur",
    ],
}


def ajouter_mots_cles(apps, schema_editor):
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
        ("scrutins", "0020_seed_thematique_agriculture"),
    ]

    operations = [
        migrations.RunPython(ajouter_mots_cles, supprimer_mots_cles),
    ]
