"""Exposés sommaires des amendements votés à l'AN et rattachement de leurs scrutins à une loi."""
import html
import re
from collections import defaultdict
from datetime import date, timedelta

from celery import shared_task
from django.db.models import Q
from django.utils.html import strip_tags

from config.taches import DUREE_IMPORT_HISTORIQUE
from integrations import assemblee_nationale as an

from ..models import Loi, Scrutin, filtre_legislature_an

from .an import an_loi_depuis_dossier
from .commun import ERREURS_RESEAU, logger

# Titre de scrutin portant sur un amendement : on retient le premier numéro,
# celui mis aux voix (un second est l'amendement parent d'un sous-amendement).
# Titres saisis à la main, d'où la tolérance aux variantes (apostrophes,
# espaces, fautes, « n° » absent). « article » est exclu avant le numéro :
# « amendements de suppression de l'article 2 » ne désigne aucun amendement.
_RE_NUMERO_AMENDEMENT = re.compile(
    r"(?:l['’]\s*|les?\s+)?(?:sous[- ]?)?amend\w*\b(?:(?!article)[^0-9])*?(\d+)",
    re.IGNORECASE,
)


def numero_amendement_depuis_titre(titre):
    """
    Numéro de l'amendement mis aux voix d'après le titre du scrutin, ou None
    s'il ne porte pas sur un amendement précis. Fonction pure.
    """
    match = _RE_NUMERO_AMENDEMENT.match(titre)
    return match.group(1) if match else None


def expose_sommaire_depuis_amendement(amendement):
    """
    Exposé sommaire d'un amendement (justification de son auteur, texte
    officiel), converti en texte brut plutôt que d'afficher du HTML externe ;
    un saut de ligne sépare les paragraphes. Chaîne vide s'il n'y en a pas.
    Fonction pure.
    """
    html_brut = ((amendement.get("corps") or {}).get("contenuAuteur") or {}).get("exposeSommaire")
    if not isinstance(html_brut, str):
        return ""
    avec_sauts_de_ligne = html_brut.replace("</p>", "</p>\n\n")
    return html.unescape(strip_tags(avec_sauts_de_ligne)).strip()


# Fenêtre de la tâche quotidienne : un exposé introuvable après un mois ne
# viendra plus, et sans borne ces scrutins feraient retélécharger chaque jour
# les archives entières pour rien.
JOURS_RECHERCHE_EXPOSES = 30

# « 921 », « I-921 » (partie d'une loi de finances), « 921 (Rect) » : le titre du
# scrutin ne porte que « 921 ».
_RE_NUMERO_LONG = re.compile(r"\s*(?:[IVX]+-)?(\d+)")

# Civilité (ou article) retirée du premier signataire, pour retrouver son nom
# dans le titre du scrutin.
_RE_CIVILITE = re.compile(r"^(?:M\.|Mme|Mlle|MM\.|Mmes|le|la)\s+", re.IGNORECASE)


def numero_court_amendement(numero_long):
    """« I-921 (Rect) » → « 921 » ; None pour un autre format (« CL87 », commission)."""
    match = _RE_NUMERO_LONG.match(numero_long or "")
    return match.group(1) if match else None


def fiche_amendement(dossier_ref, amendement):
    """
    Ce qu'il faut d'un amendement pour le rapprocher d'un scrutin :
    `{"seance", "dossier", "numero", "auteur", "expose"}`, ou None s'il a été
    examiné en commission (pas de scrutin public). « seance » est la clé du
    rapprochement : même identifiant que la séance du scrutin, None si
    l'amendement n'a pas été discuté. « auteur » départage deux amendements
    de même numéro. Fonction pure.
    """
    identification = amendement.get("identification") or {}
    if an.texte(identification.get("prefixeOrganeExamen")) != "AN":
        return None
    numero = numero_court_amendement(an.texte(identification.get("numeroLong")))
    if numero is None:
        return None
    libelle = an.texte((amendement.get("signataires") or {}).get("libelle")) or ""
    premier_signataire = html.unescape(libelle).replace("\xa0", " ").split(",")[0].strip()
    return {
        "seance": an.texte(amendement.get("seanceDiscussionRef")),
        "dossier": dossier_ref,
        "numero": numero,
        "auteur": _RE_CIVILITE.sub("", premier_signataire),
        "expose": expose_sommaire_depuis_amendement(amendement),
    }


def choisir_expose(titre, fiches):
    """
    Exposé à retenir pour le scrutin parmi les fiches de même clé, vide si
    aucune ou si le choix reste ambigu. Plusieurs fiches (deux textes dans la
    même séance, « I-921 » et « II-921 ») : seule compte celle dont l'auteur
    est cité dans le titre ; sans départage, rien plutôt qu'un exposé qui en
    justifierait un autre. Un exposé vide compte comme différent. Fonction
    pure.
    """
    return _choisir(titre, fiches, "expose") or ""


def choisir_dossier(titre, fiches):
    """
    Dossier législatif de l'amendement voté, même départage que
    choisir_expose ; il peut aboutir là où l'exposé reste ambigu (même
    dossier, exposés différents). Fonction pure.
    """
    return _choisir(titre, fiches, "dossier")


def _choisir(titre, fiches, champ):
    """
    Valeur de `champ` commune aux fiches, départagées au besoin par l'auteur cité ; None sinon.
    """
    valeurs = {fiche[champ] for fiche in fiches}
    if len(valeurs) > 1:
        titre_minuscule = titre.lower()
        valeurs = {
            fiche[champ]
            for fiche in fiches
            if fiche["auteur"] and fiche["auteur"].lower() in titre_minuscule
        }
    return valeurs.pop() if len(valeurs) == 1 else None


def _importer_exposes_sommaires(legislature, retraiter=False, depuis=None):
    """
    Ajoute leur exposé sommaire aux scrutins-amendements AN de la
    `legislature` et rattache à leur loi ceux qui n'en ont pas, depuis une
    seule lecture de l'archive des amendements.

    Rapprochement scrutin → amendement par (séance, numéro) : un numéro n'est
    unique qu'au sein d'un texte, mais une séance n'en examine le plus
    souvent qu'un, et les deux archives partagent l'identifiant de séance.
    Repli par (dossier, numéro) quand la loi est connue. Ne télécharge rien
    s'il n'y a aucun scrutin à traiter.

    `retraiter=True` recalcule aussi les exposés déjà posés, sans jamais en
    effacer un : pour un lancement manuel ponctuel. `depuis` borne la date
    des scrutins (JOURS_RECHERCHE_EXPOSES). Une loi déjà posée n'est jamais
    remplacée.

    Renvoie (exposés écrits, scrutins restés sans exposé, scrutins rattachés).
    """
    filtre = Q() if retraiter else Q(expose_sommaire="") | Q(loi__isnull=True)
    if depuis is not None:
        filtre &= Q(date_scrutin__gte=depuis)
    # Filtre fin en Python : les formes de titre sont trop variées pour SQL.
    scrutins = [
        scrutin
        for scrutin in Scrutin.objects.filter(
            filtre_legislature_an(legislature),
            chambre="AN",
            titre__icontains="amend",
        ).filter(filtre).select_related("loi")
        if numero_amendement_depuis_titre(scrutin.titre)
    ]
    if not scrutins:
        return 0, 0, 0

    seance_par_scrutin = {
        source["uid"]: an.texte(source.get("seanceRef"))
        for source in an.iter_scrutins(legislature)
    }
    cles = {}
    for scrutin in scrutins:
        numero = numero_amendement_depuis_titre(scrutin.titre)
        dossier = scrutin.loi.identifiant_source if scrutin.loi_id else None
        cles[scrutin.pk] = (
            (seance_par_scrutin.get(scrutin.identifiant_source), numero),
            (dossier, numero),
        )
    cles_seance = {par_seance for par_seance, _ in cles.values() if par_seance[0]}
    cles_dossier = {par_dossier for _, par_dossier in cles.values() if par_dossier[0]}

    fiches_par_seance = defaultdict(list)
    fiches_par_dossier = defaultdict(list)
    for dossier_ref, amendement in an.iter_amendements(legislature):
        fiche = fiche_amendement(dossier_ref, amendement)
        if fiche is None:
            continue
        par_seance = (fiche["seance"], fiche["numero"])
        if par_seance in cles_seance:
            fiches_par_seance[par_seance].append(fiche)
        par_dossier = (fiche["dossier"], fiche["numero"])
        if par_dossier in cles_dossier:
            fiches_par_dossier[par_dossier].append(fiche)

    mis_a_jour = non_trouves = 0
    scrutins_par_dossier = defaultdict(list)
    for scrutin in scrutins:
        par_seance, par_dossier = cles[scrutin.pk]
        if scrutin.loi_id is None:
            dossier = choisir_dossier(scrutin.titre, fiches_par_seance.get(par_seance, []))
            if dossier:
                scrutins_par_dossier[dossier].append(scrutin.pk)
        if scrutin.expose_sommaire and not retraiter:
            continue
        fiches = fiches_par_seance.get(par_seance) or fiches_par_dossier.get(par_dossier) or []
        expose = choisir_expose(scrutin.titre, fiches)
        if not expose:
            non_trouves += 1
            continue
        if expose == scrutin.expose_sommaire:
            continue
        scrutin.expose_sommaire = expose
        scrutin.save(update_fields=["expose_sommaire"])
        mis_a_jour += 1
    rattaches = _rattacher_scrutins_a_dossiers(legislature, scrutins_par_dossier)
    return mis_a_jour, non_trouves, rattaches


def _rattacher_scrutins_a_dossiers(legislature, scrutins_par_dossier):
    """
    Rattache les scrutins (`{dossier_ref: [pk]}`) à la Loi de leur dossier,
    sans remplacer une Loi déjà posée ; une Loi absente est créée depuis
    l'archive des dossiers, téléchargée seulement dans ce cas. Renvoie le
    nombre de scrutins rattachés.
    """
    if not scrutins_par_dossier:
        return 0
    lois = dict(
        Loi.objects.filter(identifiant_source__in=scrutins_par_dossier).values_list(
            "identifiant_source", "id"
        )
    )
    manquants = scrutins_par_dossier.keys() - lois.keys()
    if manquants:
        for dossier in an.iter_dossiers_legislatifs(legislature):
            if an.texte(dossier.get("uid")) not in manquants:
                continue
            identifiant_dossier, defaults = an_loi_depuis_dossier(dossier)
            loi, _ = Loi.objects.get_or_create(
                identifiant_source=identifiant_dossier, defaults=defaults
            )
            lois[identifiant_dossier] = loi.id
    rattaches = 0
    for dossier_ref, scrutin_ids in scrutins_par_dossier.items():
        if dossier_ref in lois:
            rattaches += Scrutin.objects.filter(id__in=scrutin_ids, loi__isnull=True).update(
                loi_id=lois[dossier_ref]
            )
    return rattaches


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_exposes_sommaires_depuis_source(self, retraiter=False):
    """
    Ajoute l'exposé sommaire de leur amendement aux scrutins-amendements de
    la législature en cours, et les rattache à leur loi quand elle manque.

    Déclenchement : Celery Beat, chaque nuit, après le reste de l'import AN,
    sur les scrutins récents encore sans exposé ou sans loi ; ou manuel
    (`retraiter=True` pour tout recalculer).

    Effets de bord : télécharge les archives « scrutins » et « amendements »
    (cette dernière en fichier temporaire, voir an.iter_amendements), sauf
    s'il n'y a rien à traiter ; mises à jour ciblées de expose_sommaire et
    loi ; crée la Loi d'un dossier absent de la base.

    Retry : 3 tentatives à 5 minutes d'intervalle sur les erreurs réseau, y
    compris une archive reçue tronquée (ArchiveTronquee).
    """
    try:
        depuis = None if retraiter else date.today() - timedelta(days=JOURS_RECHERCHE_EXPOSES)
        mis_a_jour, non_trouves, rattaches = _importer_exposes_sommaires(
            an.LEGISLATURE, retraiter, depuis
        )
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_exposes_sommaires_depuis_source: erreur réseau, nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_exposes_sommaires_depuis_source: %s scrutins mis à jour, %s non trouvés/sans "
        "exposé, %s rattachés à une loi",
        mis_a_jour,
        non_trouves,
        rattaches,
    )
    return {
        "status": "ok",
        "mis_a_jour": mis_a_jour,
        "non_trouves": non_trouves,
        "rattaches": rattaches,
    }


@shared_task(bind=True, max_retries=3, default_retry_delay=300, **DUREE_IMPORT_HISTORIQUE)
def importer_exposes_sommaires_legislatures_anterieures(self, retraiter=False):
    """
    Même traitement pour les législatures closes dont l'archive des
    amendements est lisible (an.LEGISLATURES_ANTERIEURES_AMENDEMENTS).

    Déclenchement : manuel uniquement, après l'import et le rattachement des
    scrutins de ces législatures.

    Effets de bord : mêmes écritures, sur les archives de chaque législature.
    Si l'AN sert une archive tronquée, la tâche échoue en ArchiveTronquee.

    Retry : 3 tentatives à 5 minutes d'intervalle sur les erreurs réseau,
    ArchiveTronquee comprise.
    """
    try:
        mis_a_jour = non_trouves = rattaches = 0
        for legislature in an.LEGISLATURES_ANTERIEURES_AMENDEMENTS:
            m, n, r = _importer_exposes_sommaires(legislature, retraiter)
            mis_a_jour += m
            non_trouves += n
            rattaches += r
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_exposes_sommaires_legislatures_anterieures: erreur réseau, nouvelle "
            "tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_exposes_sommaires_legislatures_anterieures: %s scrutins mis à jour, %s non "
        "trouvés/sans exposé, %s rattachés à une loi",
        mis_a_jour,
        non_trouves,
        rattaches,
    )
    return {
        "status": "ok",
        "mis_a_jour": mis_a_jour,
        "non_trouves": non_trouves,
        "rattaches": rattaches,
    }
