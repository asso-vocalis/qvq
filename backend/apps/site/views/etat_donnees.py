"""
État des données : date et résultat du dernier passage de chaque import
planifié, regroupés par source, affichés au-dessus du pied de page de toutes
les pages. Un visiteur sait ainsi de quand datent les chiffres qu'il lit, et
si une source n'a pas pu être relue.
"""
from django.shortcuts import render
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_GET
from django_celery_beat.models import PeriodicTask
from django_celery_results.models import TaskResult

from config.cache import memoiser

# Source d'une tâche, d'après le nom de sa planification (« … (AN) »,
# « … (communes, RNE) ») : premier motif trouvé. Une planification nouvelle
# sans motif reconnu tombe dans AUTRES plutôt que de disparaître.
SOURCES = [
    ("(AN)", "Assemblée nationale"),
    ("Sénat", "Sénat"),
    ("Parlement européen", "Parlement européen"),
    ("RNE", "Répertoire national des élus"),
    ("DILA", "Annuaire de l'administration (DILA)"),
    ("INSEE", "Code officiel géographique (INSEE)"),
    ("Wikipédia", "Wikidata"),
]
AUTRES = "Traitements du site"

# Statut Celery → (état affiché, libellé). Sans résultat : "jamais".
ETATS = {
    "SUCCESS": ("ok", "Réussi"),
    "FAILURE": ("echec", "En échec"),
    "REVOKED": ("echec", "Interrompu"),
    "RETRY": ("en_cours", "Nouvel essai prévu"),
    "STARTED": ("en_cours", "En cours"),
    "PENDING": ("en_cours", "En attente"),
}
JAMAIS = ("jamais", "Pas encore exécuté")
# Lancée par Beat, mais résultat déjà purgé (CELERY_RESULT_EXPIRES : un import
# mensuel le perd avant le suivant) : date connue, issue inconnue.
EXPIRE = ("jamais", "Résultat non conservé")
# Une source prend l'état le plus grave de ses tâches.
GRAVITE = ["ok", "jamais", "en_cours", "echec"]


def source_de(nom_planification):
    for motif, source in SOURCES:
        if motif in nom_planification:
            return source
    return AUTRES


def regrouper_par_source(planifications, resultats):
    """
    `planifications` : triplets (nom affiché, nom de la tâche, dernier
    lancement par Beat ou None) ; `resultats` : dernier TaskResult de chaque
    tâche, par nom de tâche. Renvoie les sources dans l'ordre de SOURCES, la
    date de la dernière mise à jour réussie (par source et globale) et le
    nombre de tâches en échec. Fonction pure.
    """
    ordre = [source for _, source in SOURCES] + [AUTRES]
    sources = {}
    for nom, tache, dernier_lancement in planifications:
        resultat = resultats.get(tache)
        if resultat:
            etat, libelle = ETATS.get(resultat.status, JAMAIS)
            date = resultat.date_done
        else:
            etat, libelle = EXPIRE if dernier_lancement else JAMAIS
            date = dernier_lancement
        nom_source = source_de(nom)
        source = sources.setdefault(
            nom_source, {"nom": nom_source, "taches": [], "etat": "ok", "derniere_maj": None}
        )
        source["taches"].append({"nom": nom, "etat": etat, "libelle": libelle, "date": date})
        if GRAVITE.index(etat) > GRAVITE.index(source["etat"]):
            source["etat"] = etat
        if etat == "ok" and (source["derniere_maj"] is None or date > source["derniere_maj"]):
            source["derniere_maj"] = date
    liste = sorted(sources.values(), key=lambda s: ordre.index(s["nom"]))
    dates = [s["derniere_maj"] for s in liste if s["derniere_maj"]]
    return {
        "sources": liste,
        "derniere_maj": max(dates, default=None),
        "nb_echecs": sum(t["etat"] == "echec" for s in liste for t in s["taches"]),
    }


def _etat_des_imports():
    planifications = list(
        PeriodicTask.objects.filter(enabled=True)
        .exclude(task__startswith="celery.")
        .order_by("name")
        .values_list("name", "task", "last_run_at")
    )
    derniers = (
        TaskResult.objects.filter(task_name__in=[tache for _, tache, _ in planifications])
        .order_by("task_name", "-date_done")
        .distinct("task_name")
        .only("task_name", "status", "date_done")
    )
    return regrouper_par_source(planifications, {r.task_name: r for r in derniers})


@require_GET
def etat_donnees(request):
    """
    Fragment htmx chargé en bas de chaque page (base.html), ou page entière
    sans JavaScript. En cache jusqu'à la fin de la prochaine tâche Celery,
    qui vide le cache (config/cache.py) : chaque page ne relit pas l'historique.
    """
    contexte = memoiser("etat_donnees", _etat_des_imports)
    fragment = request.headers.get("HX-Request") == "true"
    reponse = render(
        request,
        "site/_etat_donnees_fragment.html" if fragment else "site/etat_donnees.html",
        contexte,
    )
    patch_vary_headers(reponse, ["HX-Request"])
    return reponse
