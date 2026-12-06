"""Scrutins publics, rôles législatifs et parcours des textes du Sénat."""
from celery import shared_task
from django.utils import timezone

from apps.elus.models import Elu
from config.taches import DUREE_IMPORT_HISTORIQUE
from integrations import senat as sn

from ..models import EtapeLoi, Loi, RoleLoi, Scrutin

from .commun import ERREURS_RESEAU, logger
from .etapes import (
    PREFIXE_IDENTIFIANT_DOSLEG,
    TAILLE_LOT_ETAPES,
    etapes_completees,
    statut_depuis_etapes,
)
from .roles import TAILLE_LOT_ROLES


# Résultat lu par sn.scrutin_detail() ; autre valeur : résultat vide.
RESULTAT_PAR_LIBELLE_SENAT = {
    "adopte": Scrutin.RESULTAT_ADOPTE,
    "rejete": Scrutin.RESULTAT_REJETE,
}


def senat_loi_depuis_dossier(slug, titre):
    """
    `(identifiant_source, defaults)` d'une Loi du Sénat, d'après le slug de
    sa page senat.fr/dossier-legislatif/<slug>.html et son titre. Fonction
    pure.
    """
    defaults = {
        "titre": titre,
        "chambre": "SENAT",
        "url_source": f"https://www.senat.fr/dossier-legislatif/{slug}.html",
    }
    return slug, defaults


def scrutin_depuis_source_senat(session, numero, detail):
    """
    `(identifiant_source, defaults)` d'un scrutin du Sénat, identifié
    « senat-<session>-<numero> », sans la Loi, résolue par l'appelant. Le
    titre est tronqué à 500 caractères, mais le texte complet est gardé dans
    `description`, libre au Sénat. Fonction pure.
    """
    objet = detail["objet"] or f"Scrutin n°{numero}"
    titre = objet if len(objet) <= 500 else objet[:499] + "…"
    identifiant_source = f"senat-{session}-{numero}"
    defaults = {
        "titre": titre,
        "description": detail["objet"] or "",
        "chambre": "SENAT",
        "periode": str(session),
        "date_scrutin": detail["date"],
        "resultat": RESULTAT_PAR_LIBELLE_SENAT.get(detail["resultat_libelle"], ""),
        "url_source": (
            f"https://www.senat.fr/scrutin-public/{session}/scr{session}-{numero}.html"
        ),
    }
    return identifiant_source, defaults


def _importer_scrutins_senat(sessions):
    """
    Pour chaque session : la page liste, puis la page de chaque scrutin et
    celle de chaque dossier distinct (une seule fois par appel) ; upsert de
    Loi et de Scrutin. Un dossier déjà relié à une Loi AN y rattache ses
    scrutins sans créer de Loi du Sénat. Un scrutin sans date lisible est
    ignoré et compté, sans faire échouer l'import. Aucune suppression.
    """
    slug_vers_loi_id = dict(
        Loi.objects.filter(identifiant_senat__isnull=False).values_list("identifiant_senat", "id")
    )
    crees = mis_a_jour = ignores = 0
    lois_creees = lois_maj = 0

    for session in sessions:
        for entree in sn.iter_scrutins_session(session):
            numero = entree["numero"]
            dossier_slug = entree["dossier_slug"]

            loi_id = None
            if dossier_slug:
                loi_id = slug_vers_loi_id.get(dossier_slug)
                if loi_id is None:
                    titre_dossier = sn.dossier_legislatif(dossier_slug)["titre"]
                    identifiant_loi, defaults_loi = senat_loi_depuis_dossier(
                        dossier_slug, titre_dossier
                    )
                    loi, loi_creee = Loi.objects.update_or_create(
                        identifiant_source=identifiant_loi, defaults=defaults_loi
                    )
                    loi_id = loi.id
                    slug_vers_loi_id[dossier_slug] = loi_id
                    lois_creees += loi_creee
                    lois_maj += not loi_creee

            detail = sn.scrutin_detail(session, numero)
            if detail["date"] is None:
                ignores += 1
                continue

            identifiant_source, defaults = scrutin_depuis_source_senat(
                session, numero, detail
            )
            defaults["loi_id"] = loi_id
            _, cree = Scrutin.objects.update_or_create(
                identifiant_source=identifiant_source, defaults=defaults
            )
            crees += cree
            mis_a_jour += not cree

    return {
        "status": "ok",
        "crees": crees,
        "mis_a_jour": mis_a_jour,
        "ignores": ignores,
        "lois_creees": lois_creees,
        "lois_maj": lois_maj,
    }


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_scrutins_depuis_senat(self):
    """
    Importe les scrutins des sessions récentes du Sénat (sn.SESSIONS) et les
    lois qu'ils référencent, depuis les pages publiques de senat.fr : pas
    d'archive, une requête par scrutin et par dossier.

    Déclenchement : Celery Beat, chaque nuit, avant l'import des votes du
    Sénat ; ou manuel.

    Effets de bord : voir _importer_scrutins_senat.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        resultat = _importer_scrutins_senat(sn.SESSIONS)
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_scrutins_depuis_senat: erreur réseau, nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_scrutins_depuis_senat: %s scrutins créés, %s mis à jour, %s ignorés ; "
        "%s lois créées, %s mises à jour",
        resultat["crees"],
        resultat["mis_a_jour"],
        resultat["ignores"],
        resultat["lois_creees"],
        resultat["lois_maj"],
    )
    return resultat


@shared_task(bind=True, max_retries=3, default_retry_delay=300, **DUREE_IMPORT_HISTORIQUE)
def importer_scrutins_sessions_anterieures_senat(self):
    """
    Même import pour les sessions closes (sn.SESSIONS_ANTERIEURES), qu'il
    serait inutile de relire chaque nuit.

    Déclenchement : manuel uniquement, avant l'import des votes de ces
    sessions.

    Effets de bord : voir _importer_scrutins_senat.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        resultat = _importer_scrutins_senat(sn.SESSIONS_ANTERIEURES)
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_scrutins_sessions_anterieures_senat: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_scrutins_sessions_anterieures_senat: %s scrutins créés, %s mis à jour, %s "
        "ignorés ; %s lois créées, %s mises à jour",
        resultat["crees"],
        resultat["mis_a_jour"],
        resultat["ignores"],
        resultat["lois_creees"],
        resultat["lois_maj"],
    )
    return resultat


# Pas de « rapporteur général » au Sénat : la source ne le dit que dans le
# texte libre.
ROLE_PAR_LIBELLE_SENAT = {
    "auteur": RoleLoi.ROLE_AUTEUR,
    "rapporteur": RoleLoi.ROLE_RAPPORTEUR,
    "rapporteur pour avis": RoleLoi.ROLE_RAPPORTEUR_AVIS,
}


def _nom_elu_sans_particule(nom):
    """
    Nom sans particule de tête (« de La Provôté » → « La Provôté »), comme
    l'écrivent les pages dossier du Sénat. Fonction pure.
    """
    for particule in ("de ", "d'"):
        if nom.lower().startswith(particule):
            return nom[len(particule):]
    return nom


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_roles_legislatifs_depuis_senat(self):
    """
    Rattache aux lois ayant un dossier au Sénat leurs auteurs et rapporteurs
    sénateurs, lus sur la page publique de chaque dossier (pas d'export
    structuré). Seuls les sénateurs déjà en base sont rattachés : un nom seul,
    sans matricule, est trop fragile pour créer un élu. Les ministres cités
    sont ignorés, de même qu'un rapport de CMP mêlant les deux chambres.

    Déclenchement : Celery Beat, chaque nuit, après l'import des scrutins et
    des élus du Sénat ; ou manuel.

    Effets de bord : une requête par dossier du Sénat connu ; insertion en
    masse de RoleLoi, doublons ignorés. Aucune suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        elus_id_par_nom = {}
        for elu in Elu.objects.filter(chambre="SENAT"):
            cle = (_nom_elu_sans_particule(elu.nom).upper(), elu.prenom.upper())
            elus_id_par_nom[cle] = elu.id

        # Dossiers du Sénat : ceux des Loi du Sénat, et ceux des Loi AN qui
        # ont absorbé la leur (voir fusionner_lois_senat).
        loi_id_par_slug = dict(
            Loi.objects.filter(chambre="SENAT")
            .exclude(identifiant_source="")
            .values_list("identifiant_source", "id")
        )
        loi_id_par_slug.update(
            Loi.objects.filter(identifiant_senat__isnull=False).values_list(
                "identifiant_senat", "id"
            )
        )

        a_creer = []
        roles_ignores = 0
        for slug, loi_id in loi_id_par_slug.items():
            for role in sn.roles_dossier(slug):
                cle = (role["nom"].upper(), role["prenom"].upper())
                elu_id = elus_id_par_nom.get(cle)
                if elu_id is None:
                    roles_ignores += 1
                    continue
                a_creer.append(
                    RoleLoi(
                        elu_id=elu_id,
                        loi_id=loi_id,
                        role=ROLE_PAR_LIBELLE_SENAT[role["role"]],
                    )
                )

        RoleLoi.objects.bulk_create(
            a_creer,
            ignore_conflicts=True,
            batch_size=TAILLE_LOT_ROLES,
        )
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_roles_legislatifs_depuis_senat: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_roles_legislatifs_depuis_senat: %s rôles importés (avant dédoublonnage "
        "par l'upsert), %s ignorés (élu non trouvé en base, typiquement un ministre "
        "déposant un projet de loi, ou un ancien sénateur jamais importé)",
        len(a_creer),
        roles_ignores,
    )
    return {"status": "ok", "roles": len(a_creer), "roles_ignores": roles_ignores}


# Traduction du parcours dosleg en étapes au format des codes d'acte de l'AN
# (EtapeLoi.code_acte), dont dépendent la frise de la fiche loi et le calcul
# du statut. Clé : `oritxt`, l'origine d'une version du texte.
SUFFIXE_PAR_ORIGINE_DOSLEG = {
    # Dépôt, ou transmission à l'autre chambre.
    **dict.fromkeys(("0", "1", "3", "4", "38", "46"), "DEPOT"),
    # Texte adopté, ou rejeté, par la commission.
    **dict.fromkeys(("23", "25", "28", "29", "30", "33", "36", "48"), "COM-FOND-RAPPORT"),
    # Décision en séance (ou du Congrès).
    **dict.fromkeys(
        (
            "2", "5", "6", "7", "8", "9", "11", "14", "16", "17", "18", "19", "20", "21",
            "22", "26", "27", "31", "34", "39", "40", "41", "42", "43", "44", "45",
        ),
        "DEBATS-DEC",
    ),
    **dict.fromkeys(("10", "15", "24"), "RTRINI"),
    "13": "COM-FOND-SAISIE",
}

# Libellés de l'étape, à la manière de ceux de l'AN ; la source ne décrit
# que la version du texte (« de la commission »).
LIBELLE_PAR_SUFFIXE_DOSLEG = {
    "DEPOT": "Dépôt du texte",
    "COM-FOND-RAPPORT": "Texte de la commission",
    "DEBATS-DEC": "Décision",
    "RTRINI": "Retrait",
    "COM-FOND-SAISIE": "Renvoi en commission",
}

# Origines d'un rejet en commission : conclusion à afficher.
ORIGINES_REJET_COMMISSION_DOSLEG = {"25", "28", "48"}

# Lecture (`typlec`) -> préfixe du code d'acte après la chambre (« SN1 »).
# La CMP et le Congrès ont leurs propres codes, le référendum n'en a pas.
PREFIXE_PAR_LECTURE_DOSLEG = {"1": "1", "2": "2", "3": "3", "7": "4", "5": "NLEC", "6": "LDEF"}
# Phase affichée comme à l'AN, dont la frise retire « (1ère assemblée
# saisie) » : « 1ère lecture » plutôt que « Première lecture ».
PHASE_PAR_LECTURE_DOSLEG = {"1": "1ère lecture"}
LECTURE_CMP_DOSLEG = "4"
LECTURE_CONGRES_DOSLEG = "8"

# Groupes de `typloi` qui sont des textes de loi (conventions comprises) :
# seuls à recevoir un statut, comme à l'AN (voir etapes.PROCEDURES_LOI).
GROUPES_LOI_DOSLEG = {"pjl", "ppl", "cvn"}

# Ordre d'un complément dosleg ajouté à une loi AN : après toutes les étapes
# AN du même jour, dont l'ordre est leur rang dans le dossier.
ORDRE_COMPLEMENT_DOSLEG = 1_000_000

# Écart toléré entre la date AN et la date dosleg d'une même décision.
TOLERANCE_JOURS_COMPLEMENT_DOSLEG = 3

_CHAMBRE_PAR_ASSEMBLEE_DOSLEG = {"S": "SENAT", "A": "AN"}


def _code_et_chambre_dosleg(texte, suffixe):
    """`(code_acte, chambre)` d'une version du texte, ou None si intraduisible."""
    chambre = _CHAMBRE_PAR_ASSEMBLEE_DOSLEG.get(
        texte["assemblee_origine"]
    ) or _CHAMBRE_PAR_ASSEMBLEE_DOSLEG.get(texte["assemblee"], "")
    sigle = {"SENAT": "SN", "AN": "AN"}.get(chambre)
    if texte["lecture"] == LECTURE_CMP_DOSLEG:
        if suffixe == "DEBATS-DEC" and sigle:
            return f"CMP-DEBATS-{sigle}-DEC", chambre
        if suffixe == "COM-FOND-RAPPORT":
            return "CMP-DEC", ""
        if suffixe == "DEPOT":
            return "CMP-DEPOT", ""
        return None
    if texte["lecture"] == LECTURE_CONGRES_DOSLEG:
        return ("CONGRES-DEBATS-DEC", "") if suffixe == "DEBATS-DEC" else None
    prefixe = PREFIXE_PAR_LECTURE_DOSLEG.get(texte["lecture"])
    if prefixe is None or sigle is None:
        return None
    return f"{sigle}{prefixe}-{suffixe}", chambre


def etapes_depuis_dossier_dosleg(dossier):
    """
    `(étapes, origines ignorées)` d'un dossier dosleg (voir
    sn.dossiers_depuis_tables_dosleg) : étapes au format de
    etapes.etapes_depuis_dossier (AN), prêtes pour l'upsert d'EtapeLoi, et
    codes `oritxt` des versions du texte non traduites, plutôt que devinées.
    Ajoute la décision du Conseil constitutionnel et la promulgation. Tri
    stable par date. Fonction pure.
    """
    etapes = []
    ignorees = []
    for texte in dossier["textes"]:
        suffixe = SUFFIXE_PAR_ORIGINE_DOSLEG.get(texte["origine"])
        code_et_chambre = _code_et_chambre_dosleg(texte, suffixe) if suffixe else None
        if code_et_chambre is None:
            ignorees.append(texte["origine"])
            continue
        code, chambre = code_et_chambre
        if code == "CMP-DEC":
            libelle = "Texte de la commission mixte paritaire"
            conclusion = (
                "Désaccord" if texte["origine"] in ORIGINES_REJET_COMMISSION_DOSLEG else "Accord"
            )
        else:
            libelle = LIBELLE_PAR_SUFFIXE_DOSLEG[suffixe]
            if suffixe == "DEBATS-DEC":
                conclusion = texte["libelle_origine"]
            elif texte["origine"] in ORIGINES_REJET_COMMISSION_DOSLEG:
                conclusion = "rejeté"
            else:
                conclusion = ""
        etapes.append(
            {
                "identifiant_source": f"{PREFIXE_IDENTIFIANT_DOSLEG}T{texte['texcod']}",
                "code_acte": code,
                "libelle": libelle,
                "phase": PHASE_PAR_LECTURE_DOSLEG.get(texte["lecture"], texte["libelle_lecture"])[:255],
                "chambre": chambre,
                "organe": (texte["organe"] if "-COM-" in code else "")[:255],
                "date": texte["date"],
                "conclusion": conclusion[:255],
            }
        )

    if dossier["date_decision_cc"] and dossier["decision_cc"]:
        etapes.append(
            {
                "identifiant_source": f"{PREFIXE_IDENTIFIANT_DOSLEG}{dossier['loicod']}-CC",
                "code_acte": "CC-CONCLUSION",
                "libelle": "Décision du Conseil constitutionnel",
                "phase": "Conseil constitutionnel",
                "chambre": "",
                "organe": "",
                "date": dossier["date_decision_cc"],
                "conclusion": dossier["decision_cc"].capitalize(),
            }
        )
    if dossier["date_promulgation"]:
        etapes.append(
            {
                "identifiant_source": f"{PREFIXE_IDENTIFIANT_DOSLEG}{dossier['loicod']}-PROM",
                "code_acte": "PROM-PUB",
                "libelle": "Promulgation de la loi",
                "phase": "Promulgation de la loi",
                "chambre": "",
                "organe": "",
                "date": dossier["date_promulgation"],
                "conclusion": "",
            }
        )

    etapes.sort(key=lambda etape: etape["date"])
    for ordre, etape in enumerate(etapes):
        etape["ordre"] = ordre
    return etapes, ignorees


def _cle_etape_decisive(etape):
    """Catégorie d'une étape décisive (décision, Conseil constitutionnel, promulgation), sinon None."""
    code = etape["code_acte"]
    if code == "PROM-PUB":
        return ("PROM", "")
    if code == "CC-CONCLUSION":
        return ("CC", "")
    if code.endswith("DEBATS-DEC"):
        return ("DEC", etape["chambre"])
    return None


def complements_dosleg(etapes_an, etapes_dosleg):
    """
    Étapes décisives de dosleg (décisions en séance, Conseil
    constitutionnel, promulgation) absentes du parcours AN d'une loi :
    celles sans étape AN de même catégorie et de même chambre à
    TOLERANCE_JOURS_COMPLEMENT_DOSLEG jours près, et jamais une seconde
    promulgation (AN et Journal officiel diffèrent de quelques jours par
    construction). Les étapes de commission ne sont pas reprises : l'AN les
    détaille davantage. Ordre décalé de ORDRE_COMPLEMENT_DOSLEG. Fonction
    pure.
    """
    dates_an = {}
    for etape in etapes_an:
        cle = _cle_etape_decisive(etape)
        if cle:
            dates_an.setdefault(cle, []).append(etape["date"])
    complements = []
    for etape in etapes_dosleg:
        cle = _cle_etape_decisive(etape)
        if cle is None:
            continue
        if cle == ("PROM", "") and cle in dates_an:
            continue
        if any(
            abs((etape["date"] - jour).days) <= TOLERANCE_JOURS_COMPLEMENT_DOSLEG
            for jour in dates_an.get(cle, [])
        ):
            continue
        complements.append({**etape, "ordre": ORDRE_COMPLEMENT_DOSLEG + etape["ordre"]})
    return complements


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_etapes_lois_depuis_senat(self):
    """
    Donne leur parcours aux lois du Sénat sans dossier AN, et leur statut
    aux textes de loi parmi elles. Complète aussi le parcours des lois AN
    reliées à un dossier du Sénat (Loi.identifiant_senat) des décisions qui
    manquent à leur dossier AN (complements_dosleg), puis recalcule leur
    statut : le dossier AN s'arrête parfois avant la fin du texte (changement
    de législature, décision du Sénat non reportée).

    Déclenchement : Celery Beat, chaque nuit, après l'import des scrutins du
    Sénat, qui crée les nouvelles lois du Sénat ; ou manuel.

    Effets de bord : télécharge le dump dosleg de data.senat.fr ; upsert
    d'EtapeLoi, suppression des étapes dosleg disparues de la source (ou
    devenues inutiles, l'AN ayant rattrapé son retard) pour les lois
    traitées ; mise à jour du statut. Un dump publié vide fait échouer la
    tâche (DumpSenatVide) sans rien écrire.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement ;
    toute autre erreur remonte aussitôt.
    """
    aujourd_hui = timezone.localdate()
    lois_par_signet = {
        loi.identifiant_source: loi
        for loi in Loi.objects.filter(chambre="SENAT").only(
            "id", "identifiant_source", "statut", "statut_chambre"
        )
    }
    lois_an_par_signet = {
        loi.identifiant_senat: loi
        for loi in Loi.objects.filter(identifiant_senat__isnull=False).only(
            "id", "identifiant_senat", "statut", "statut_chambre"
        )
    }
    etapes_an_par_loi = {}
    for etape in (
        EtapeLoi.objects.filter(loi__identifiant_senat__isnull=False)
        .exclude(identifiant_source__startswith=PREFIXE_IDENTIFIANT_DOSLEG)
        .values("loi_id", "code_acte", "date", "ordre", "chambre", "conclusion")
    ):
        etapes_an_par_loi.setdefault(etape["loi_id"], []).append(etape)

    lois_traitees = {}
    lois_completees = 0
    etapes_a_ecrire = []
    origines_ignorees = {}
    try:
        for dossier in sn.iter_dossiers_dosleg():
            loi_an = lois_an_par_signet.get(dossier["signet"])
            loi = loi_an or lois_par_signet.get(dossier["signet"])
            if loi is None:
                continue
            etapes, ignorees = etapes_depuis_dossier_dosleg(dossier)
            lois_traitees[loi.id] = loi
            if loi_an:
                etapes_an = etapes_an_par_loi.get(loi.id, [])
                etapes = complements_dosleg(etapes_an, etapes)
                lois_completees += bool(etapes)
                # Statut vide : l'import AN a jugé que ce n'est pas un texte de loi.
                if loi.statut:
                    loi.statut, loi.statut_chambre = statut_depuis_etapes(
                        etapes_completees(etapes_an, etapes), aujourd_hui
                    )
            else:
                for origine in ignorees:
                    origines_ignorees[origine] = origines_ignorees.get(origine, 0) + 1
                if dossier["groupe"] in GROUPES_LOI_DOSLEG and etapes:
                    loi.statut, loi.statut_chambre = statut_depuis_etapes(etapes, aujourd_hui)
                else:
                    loi.statut, loi.statut_chambre = "", ""
            etapes_a_ecrire.extend(EtapeLoi(loi_id=loi.id, **etape) for etape in etapes)
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_etapes_lois_depuis_senat: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    EtapeLoi.objects.bulk_create(
        etapes_a_ecrire,
        update_conflicts=True,
        unique_fields=["identifiant_source"],
        update_fields=[
            "loi", "code_acte", "libelle", "phase", "chambre", "organe", "date", "ordre",
            "conclusion",
        ],
        batch_size=TAILLE_LOT_ETAPES,
    )
    supprimees, _ = (
        EtapeLoi.objects.filter(
            loi_id__in=lois_traitees.keys(),
            identifiant_source__startswith=PREFIXE_IDENTIFIANT_DOSLEG,
        )
        .exclude(identifiant_source__in=[etape.identifiant_source for etape in etapes_a_ecrire])
        .delete()
    )
    Loi.objects.bulk_update(
        lois_traitees.values(), ["statut", "statut_chambre"], batch_size=1000
    )

    lois_senat = len(lois_traitees.keys() - {loi.id for loi in lois_an_par_signet.values()})
    logger.info(
        "importer_etapes_lois_depuis_senat: %s lois du Sénat sur %s trouvées dans dosleg, "
        "%s lois AN complétées, %s étapes, %s supprimées, versions ignorées par origine : %s",
        lois_senat,
        len(lois_par_signet),
        lois_completees,
        len(etapes_a_ecrire),
        supprimees,
        origines_ignorees,
    )
    return {
        "status": "ok",
        "lois": lois_senat,
        "lois_absentes_de_dosleg": len(lois_par_signet) - lois_senat,
        "lois_an_completees": lois_completees,
        "etapes": len(etapes_a_ecrire),
        "etapes_supprimees": supprimees,
        "versions_ignorees": origines_ignorees,
    }
