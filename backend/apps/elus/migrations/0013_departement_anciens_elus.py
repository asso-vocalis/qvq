"""
Renseigne Elu.departement_nom (et numero_circonscription pour un·e député·e)
des ancien·nes élu·es AN/Sénat qui ne l'avaient pas, à partir de leur libellé
`circonscription` ("Ain (5e circonscription)" pour un·e député·e, le nom du
département seul pour un·e sénateur·ice).

Ces élu·es ont été créé·es avant l'ajout de ces champs (législatures/sessions
antérieures, sénateur·ices importé·es à la volée par les votes) puis jamais
mis·es à jour : l'import historique ne crée que les élu·es absent·es
(`get_or_create`). Sans département, ils et elles manquaient dans la liste
"anciens élus de cette circonscription" de "Trouver mes élus" (325 élu·es
constaté·es le 2026-10-02, tous avec un libellé exploitable). Les nouveaux
imports renseignent déjà ces champs : rattrapage ponctuel.

Les alias de département sont recopiés de apps.elus.tasks._ALIAS_DEPARTEMENT
plutôt qu'importés : une migration doit rester rejouable telle quelle même si
le code applicatif évolue ensuite.
"""

import re

from django.db import migrations

ALIAS = {
    "Réunion": "La Réunion",
    "Alpes de Haute-Provence": "Alpes-de-Haute-Provence",
}

_LIBELLE_DEPUTE = re.compile(r"^(.+?) \((\d+)(?:e|er|re|ère)? circonscription\)$")


def departement_depuis_libelle(chambre, libelle):
    """
    `(departement_nom, numero_circonscription)` tiré du libellé, ou None s'il
    n'est pas exploitable (on laisse alors l'élu·e tel quel).
    """
    libelle = (libelle or "").strip()
    if not libelle:
        return None
    if chambre == "SENAT":
        return ALIAS.get(libelle, libelle), None
    correspondance = _LIBELLE_DEPUTE.match(libelle)
    if not correspondance:
        return None
    departement = correspondance.group(1)
    return ALIAS.get(departement, departement), int(correspondance.group(2))


def renseigner(apps, schema_editor):
    Elu = apps.get_model("elus", "Elu")
    a_corriger = Elu.objects.filter(chambre__in=["AN", "SENAT"], departement_nom="")
    for elu in a_corriger.only("id", "chambre", "circonscription"):
        resultat = departement_depuis_libelle(elu.chambre, elu.circonscription)
        if resultat is None:
            continue
        departement_nom, numero = resultat
        Elu.objects.filter(pk=elu.pk).update(
            departement_nom=departement_nom, numero_circonscription=numero
        )


class Migration(migrations.Migration):
    dependencies = [
        ("elus", "0012_normalise_departement_nom"),
    ]

    # Pas de retour arrière : vider à nouveau ces champs ne ferait que
    # réintroduire le trou corrigé ici.
    operations = [
        migrations.RunPython(renseigner, migrations.RunPython.noop),
    ]
