"""Étapes des dossiers législatifs (EtapeLoi) et statut des lois qui en découle."""
from datetime import date

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from config.taches import DUREE_IMPORT_HISTORIQUE
from integrations import assemblee_nationale as an

from ..models import EtapeLoi, Loi, RoleLoi, Scrutin

from .an import _scrutins_references_par_acte, an_loi_depuis_dossier, an_nature_depuis_dossier
from .commun import ERREURS_RESEAU, logger


# Procédures (`procedureParlementaire.code`) qui sont des textes de loi, de
# toute nature ; pas les résolutions, rapports, commissions d'enquête ni
# motions de censure.
PROCEDURES_LOI = {"1", "2", "3", "4", "5", "6", "7", "21", "23", "33"}

# Étapes sans effet sur l'avancement du texte, ignorées pour son statut :
# procédure accélérée, documents joints au dépôt, rapports d'application
# publiés après la promulgation.
SUFFIXES_NEUTRES_STATUT = ("PROCACC", "ETI", "AVCE", "ACIN", "DPTLETTRECT")
MARQUEURS_NEUTRES_STATUT = ("-APPLI",)

# Étapes qui ne prouvent aucun examen (dépôt, renvoi automatique en
# commission) : un texte qui n'a que celles-là n'est jamais affiché, ce qui
# écarte la plupart des propositions de loi.
SUFFIXES_SANS_EXAMEN = ("DEPOT", "SAISIE") + SUFFIXES_NEUTRES_STATUT

# Codes d'acte de la séance publique : débats, motions, déclarations du
# Gouvernement (49.3 notamment).
MARQUEURS_SEANCE = ("DEBATS", "MOTION", "DGVT")

TAILLE_LOT_ETAPES = 5000

# Étapes lues dans la base dosleg du Sénat (voir tasks/senat.py) : l'import
# AN ne les supprime pas, et en tient compte pour le statut.
PREFIXE_IDENTIFIANT_DOSLEG = "SNDL-"


def chambre_depuis_code_acte(code):
    """
    Chambre d'un acte d'après son code : préfixe « AN »/« SN » pour une
    lecture, « -AN- »/« -SN- » pour le texte de CMP. Vide pour les actes
    communs (CMP, Conseil constitutionnel, promulgation). Fonction pure.
    """
    if code.startswith("AN"):
        return "AN"
    if code.startswith("SN"):
        return "SENAT"
    if code.startswith("CMP-DEBATS-AN"):
        return "AN"
    if code.startswith("CMP-DEBATS-SN"):
        return "SENAT"
    return ""


def _ref_texte(acte):
    """
    Référence du texte d'un acte : le texte adopté d'une décision (pas sa
    version provisoire), sinon le texte de la commission d'un rapport, sinon
    le document joint (texte déposé, rapport, avis) ; "" sans document.
    """
    for associe in an.comme_liste((acte.get("textesAssocies") or {}).get("texteAssocie")):
        if associe.get("typeTexte") == "BTA":
            return an.texte(associe.get("refTexteAssocie")) or ""
    return an.texte(acte.get("texteAdopte")) or an.texte(acte.get("texteAssocie")) or ""


def etapes_depuis_dossier(dossier, noms_organes):
    """
    Étapes datées d'un dossier, triées, prêtes pour l'upsert d'EtapeLoi
    (sans `loi` ni `scrutin` ; `scrutins` liste les scrutins référencés).
    Seuls les actes datés comptent : les nœuds intermédiaires de l'arbre sont
    des regroupements, dont la racine donne la `phase`. `noms_organes` nomme
    les commissions. Tri stable par date et heure. Fonction pure.
    """
    etapes = []

    def parcourir(actes, phase):
        for acte in an.comme_liste(actes):
            code = acte.get("codeActe") or ""
            libelle = (acte.get("libelleActe") or {}).get("nomCanonique") or code
            phase_acte = phase or libelle
            date_acte = acte.get("dateActe")
            if date_acte:
                organe = ""
                if "-COM" in code and not code.startswith("CMP"):
                    organe = noms_organes.get(an.texte(acte.get("organeRef")), "")
                conclusion = acte.get("statutConclusion")
                if not isinstance(conclusion, dict):
                    conclusion = {}
                etapes.append(
                    {
                        "identifiant_source": an.texte(acte["uid"]),
                        "code_acte": code,
                        "libelle": libelle[:255],
                        "phase": phase_acte[:255],
                        "chambre": chambre_depuis_code_acte(code),
                        "organe": organe[:255],
                        "date_heure": date_acte,
                        "date": date.fromisoformat(date_acte[:10]),
                        "conclusion": (conclusion.get("libelle") or "")[:255],
                        "texte": _ref_texte(acte),
                        "scrutins": sorted(_scrutins_references_par_acte(acte)),
                    }
                )
            parcourir((acte.get("actesLegislatifs") or {}).get("acteLegislatif"), phase_acte)

    parcourir((dossier.get("actesLegislatifs") or {}).get("acteLegislatif"), None)
    etapes.sort(key=lambda etape: etape["date_heure"])
    for ordre, etape in enumerate(etapes):
        etape["ordre"] = ordre
        del etape["date_heure"]
    return etapes


def est_loi_examinee(dossier, etapes):
    """
    Vrai pour un texte de loi (PROCEDURES_LOI) qui a dépassé le dépôt : il
    mérite alors une Loi même sans scrutin. Faux pour un dossier fusionné
    dans un autre. Fonction pure.
    """
    procedure = an.texte((dossier.get("procedureParlementaire") or {}).get("code"))
    if procedure not in PROCEDURES_LOI:
        return False
    # Dossier fusionné dans un autre, qui porte la suite de son examen.
    if dossier.get("fusionDossier"):
        return False
    return any(not etape["code_acte"].endswith(SUFFIXES_SANS_EXAMEN) for etape in etapes)


def _conclusion_adoptee(conclusion):
    # Toutes les issues favorables : « adoptée », « modifiée », « considéré
    # comme adopté » (49.3), « devenu résolution du Sénat » (dosleg)...
    texte_conclusion = conclusion.lower()
    return (
        texte_conclusion.startswith(("adopt", "modifi", "devenu résolution"))
        or "comme adopt" in texte_conclusion
    )


def _conclusion_rejetee(conclusion):
    texte_conclusion = conclusion.lower()
    return texte_conclusion.startswith("rejet") or "comme rejet" in texte_conclusion


def _conclusion_definitive(conclusion):
    # « adopté définitivement », adoption par le Congrès, résolution du
    # Sénat : le vote met fin à la navette.
    texte_conclusion = conclusion.lower()
    return any(
        marqueur in texte_conclusion
        for marqueur in ("sans modification", "conforme", "définitiv", "congrès", "devenu résolution")
    )


def etapes_completees(etapes, complements):
    """
    Étapes d'une loi AN et ses compléments dosleg, dans l'ordre de la frise
    (date, puis ordre : un complément suit les étapes AN du même jour).
    Fonction pure.
    """
    return sorted([*etapes, *complements], key=lambda etape: (etape["date"], etape["ordre"]))


def statut_depuis_etapes(etapes, aujourd_hui, debut_legislature=an.DEBUT_LEGISLATURE):
    """
    `(Loi.statut, Loi.statut_chambre)` d'après les étapes (règles :
    _statut_brut_depuis_etapes), plus une règle : un texte encore « en
    cours » dont la dernière étape précède `debut_legislature` n'a pas
    abouti. Un texte repris depuis garde son statut, sa dernière étape étant
    récente. Fonction pure.
    """
    statut, chambre = _statut_brut_depuis_etapes(etapes, aujourd_hui)
    if statut in Loi.STATUTS_EN_COURS:
        derniere_date = max(
            etape["date"] for etape in etapes if etape["date"] <= aujourd_hui
        )
        if derniere_date < debut_legislature:
            return Loi.STATUT_NON_ABOUTI, ""
    return statut, chambre


def _statut_brut_depuis_etapes(etapes, aujourd_hui):
    """
    `(Loi.statut, Loi.statut_chambre)` d'après la dernière étape déjà passée
    (une réunion à l'agenda ne compte pas), étapes neutres exclues ;
    `("", "")` sans étape exploitable.

    Règles, selon le code de cette étape :
    - promulgation → PROMULGUEE ; retrait → RETIREE ;
    - Conseil constitutionnel → ADOPTEE, sauf décision « Non conforme » →
      CENSUREE ;
    - décision en séance : rejet → REJETEE ; adoption définitive (conforme,
      sans modification, « définitivement », par le Congrès, lecture
      définitive, texte de CMP adopté) → ADOPTEE ;
      autre adoption → EN_NAVETTE ;
    - séance sans décision, motion, déclaration du Gouvernement → EN_SEANCE ;
    - CMP hors séance → EN_CMP ;
    - dépôt ou renvoi en commission → EN_NAVETTE si une chambre a déjà
      adopté le texte, DEPOSEE sinon ;
    - autre étape de commission → EN_COMMISSION.

    La chambre est celle où se trouve le texte (ou qui l'a rejeté, retiré),
    vide quand la notion n'a pas de sens. Fonction pure.
    """
    passees = [
        etape
        for etape in etapes
        if etape["date"] <= aujourd_hui
        and not etape["code_acte"].endswith(SUFFIXES_NEUTRES_STATUT)
        and not any(marqueur in etape["code_acte"] for marqueur in MARQUEURS_NEUTRES_STATUT)
    ]
    if not passees:
        return "", ""
    derniere = passees[-1]
    code = derniere["code_acte"]
    chambre = derniere["chambre"]
    conclusion = derniere["conclusion"]
    autre_chambre = {"AN": "SENAT", "SENAT": "AN"}.get(chambre, "")

    if code.startswith("PROM"):
        return Loi.STATUT_PROMULGUEE, ""
    if code.endswith("RTRINI"):
        return Loi.STATUT_RETIREE, chambre
    if code.startswith("CC"):
        if conclusion.lower().startswith("non conforme"):
            return Loi.STATUT_CENSUREE, ""
        return Loi.STATUT_ADOPTEE, ""
    if "DEBATS" in code and code.endswith("DEC"):
        if _conclusion_rejetee(conclusion):
            return Loi.STATUT_REJETEE, chambre
        if _conclusion_adoptee(conclusion):
            decisions_cmp = {
                etape["code_acte"]: etape["conclusion"]
                for etape in passees
                if etape["code_acte"] in {"CMP-DEBATS-AN-DEC", "CMP-DEBATS-SN-DEC"}
            }
            definitive = (
                _conclusion_definitive(conclusion)
                or "LDEF" in code
                or (
                    len(decisions_cmp) == 2
                    and all(_conclusion_adoptee(c) for c in decisions_cmp.values())
                )
            )
            if definitive:
                return Loi.STATUT_ADOPTEE, ""
            return Loi.STATUT_EN_NAVETTE, autre_chambre
        return Loi.STATUT_EN_SEANCE, chambre
    if any(marqueur in code for marqueur in MARQUEURS_SEANCE):
        return Loi.STATUT_EN_SEANCE, chambre
    if code.startswith("CMP"):
        return Loi.STATUT_EN_CMP, ""
    if code.endswith(("DEPOT", "SAISIE")):
        deja_adopte = any(
            "DEBATS" in etape["code_acte"]
            and etape["code_acte"].endswith("DEC")
            and _conclusion_adoptee(etape["conclusion"])
            for etape in passees
        )
        return (Loi.STATUT_EN_NAVETTE if deja_adopte else Loi.STATUT_DEPOSEE), chambre
    return Loi.STATUT_EN_COMMISSION, chambre


def _importer_etapes(dossiers, noms_organes, aujourd_hui):
    """
    Pour chaque dossier ayant déjà une Loi, ou texte de loi examiné (sa Loi
    est alors créée) : upsert de ses étapes, suppression de celles disparues
    de la source (réunion déprogrammée) sauf les compléments dosleg, mise à
    jour du statut (compléments compris) et du lien vers le dossier du Sénat (sans le prendre à une autre Loi), puis fusion
    des lois du Sénat ainsi reliées. Renvoie (lois créées, lois traitées,
    étapes, lois du Sénat fusionnées).
    """
    lois_par_identifiant = {
        loi.identifiant_source: loi
        for loi in Loi.objects.filter(chambre="AN").only(
            "id", "identifiant_source", "identifiant_senat", "statut", "statut_chambre", "nature"
        )
    }
    loi_id_par_slug_senat = {
        loi.identifiant_senat: loi.id
        for loi in lois_par_identifiant.values()
        if loi.identifiant_senat
    }
    scrutins_id_par_identifiant = dict(
        Scrutin.objects.filter(chambre="AN").values_list("identifiant_source", "id")
    )
    complements_dosleg = {}
    for etape in EtapeLoi.objects.filter(
        identifiant_source__startswith=PREFIXE_IDENTIFIANT_DOSLEG, loi__chambre="AN"
    ).values("loi_id", "code_acte", "date", "ordre", "chambre", "conclusion"):
        complements_dosleg.setdefault(etape["loi_id"], []).append(etape)

    etapes_par_identifiant = {}
    lois_traitees = {}
    lois_creees = 0
    for dossier in dossiers:
        identifiant_dossier = an.texte(dossier["uid"])
        etapes = etapes_depuis_dossier(dossier, noms_organes)
        loi = lois_par_identifiant.get(identifiant_dossier)
        if loi is None:
            if not est_loi_examinee(dossier, etapes):
                continue
            identifiant_dossier, defaults = an_loi_depuis_dossier(dossier)
            loi = Loi.objects.create(identifiant_source=identifiant_dossier, **defaults)
            lois_par_identifiant[identifiant_dossier] = loi
            lois_creees += 1

        # Statut réservé aux textes de loi : une motion ou une résolution garde
        # l'affichage par vote sur l'ensemble.
        if an.texte((dossier.get("procedureParlementaire") or {}).get("code")) in PROCEDURES_LOI:
            loi.statut, loi.statut_chambre = statut_depuis_etapes(
                etapes_completees(etapes, complements_dosleg.get(loi.id, [])), aujourd_hui
            )
        else:
            loi.statut, loi.statut_chambre = "", ""
        loi.nature = an_nature_depuis_dossier(dossier)
        slug_senat = an.slug_dossier_senat(dossier)
        if slug_senat and loi_id_par_slug_senat.get(slug_senat, loi.id) == loi.id:
            loi.identifiant_senat = slug_senat
            loi_id_par_slug_senat[slug_senat] = loi.id
        lois_traitees[loi.id] = loi
        for etape in etapes:
            scrutin_id = next(
                (
                    scrutins_id_par_identifiant[ref]
                    for ref in etape.pop("scrutins")
                    if ref in scrutins_id_par_identifiant
                ),
                None,
            )
            # Dédoublonné : ON CONFLICT DO UPDATE ne peut pas modifier deux fois
            # la même ligne dans un lot.
            etapes_par_identifiant[etape["identifiant_source"]] = EtapeLoi(
                loi_id=loi.id, scrutin_id=scrutin_id, **etape
            )

    EtapeLoi.objects.bulk_create(
        list(etapes_par_identifiant.values()),
        update_conflicts=True,
        unique_fields=["identifiant_source"],
        update_fields=[
            "loi",
            "code_acte",
            "libelle",
            "phase",
            "chambre",
            "organe",
            "date",
            "ordre",
            "conclusion",
            "texte",
            "scrutin",
        ],
        batch_size=TAILLE_LOT_ETAPES,
    )
    EtapeLoi.objects.filter(loi_id__in=lois_traitees.keys()).exclude(
        identifiant_source__in=etapes_par_identifiant.keys()
    ).exclude(identifiant_source__startswith=PREFIXE_IDENTIFIANT_DOSLEG).delete()
    Loi.objects.bulk_update(
        lois_traitees.values(),
        ["statut", "statut_chambre", "identifiant_senat", "nature"],
        batch_size=1000,
    )
    return (
        lois_creees,
        len(lois_traitees),
        len(etapes_par_identifiant),
        fusionner_lois_senat(),
    )


def fusionner_lois_senat():
    """
    Fusionne chaque Loi du Sénat dans la Loi AN du même texte
    (Loi.identifiant_senat) : ses scrutins et rôles passent sur la Loi AN,
    puis elle est supprimée, avec son adresse et ses thématiques. Un texte
    examiné par les deux chambres a ainsi une seule fiche, avec tous ses
    votes et son parcours complet.

    Une transaction par loi : une interruption laisse chaque texte intact ou
    entièrement fusionné. Renvoie le nombre de lois fusionnées.
    """
    loi_id_par_slug_senat = dict(
        Loi.objects.filter(identifiant_senat__isnull=False).values_list("identifiant_senat", "id")
    )
    fusionnees = 0
    for ancienne in Loi.objects.filter(
        chambre="SENAT", identifiant_source__in=loi_id_par_slug_senat.keys()
    ):
        loi_id = loi_id_par_slug_senat[ancienne.identifiant_source]
        with transaction.atomic():
            Scrutin.objects.filter(loi=ancienne).update(loi_id=loi_id)
            # Le même rôle peut déjà exister sur la Loi AN.
            RoleLoi.objects.bulk_create(
                [
                    RoleLoi(elu_id=role.elu_id, loi_id=loi_id, role=role.role)
                    for role in ancienne.roles.all()
                ],
                ignore_conflicts=True,
            )
            ancienne.delete()
        fusionnees += 1
    return fusionnees


def nom_organe_pour_etape(organe):
    """
    Nom de la commission d'une étape : son libellé, sauf pour une commission
    spéciale, réduite à « Commission spéciale » (son libellé officiel reprend
    tout l'intitulé du texte, déjà en titre de la fiche). Fonction pure.
    """
    if organe.get("codeType") == "CNPS":
        return "Commission spéciale"
    return organe.get("libelle") or ""


def _noms_organes_an():
    """Référentiel organeRef → nom affiché des organes de l'AN, Sénat compris."""
    return {an.texte(organe["uid"]): nom_organe_pour_etape(organe) for organe in an.iter_organes()}


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_etapes_lois_depuis_source(self):
    """
    Importe les étapes des dossiers de la législature en cours et met à jour
    le statut de leurs lois. Crée la Loi d'un texte examiné qui n'en avait
    pas faute de scrutin : c'est ce qui fait apparaître un texte encore en
    commission.

    Déclenchement : Celery Beat, chaque nuit, après le rattachement des
    scrutins aux dossiers et avant l'import des rôles ; ou manuel.

    Effets de bord : télécharge l'archive « dossiers législatifs » et le
    référentiel des organes de l'AN ; crée des Loi ; upsert d'EtapeLoi,
    suppression des étapes disparues de la source (pas des compléments
    dosleg) ; mise à jour du statut ;
    fusion des lois du Sénat reliées (déplace scrutins et rôles, supprime la
    loi du Sénat).

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement ;
    toute autre erreur remonte aussitôt.
    """
    try:
        lois_creees, lois, etapes, fusionnees = _importer_etapes(
            an.iter_dossiers_legislatifs(), _noms_organes_an(), timezone.localdate()
        )
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_etapes_lois_depuis_source: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_etapes_lois_depuis_source: %s lois traitées (dont %s créées), %s étapes, "
        "%s lois du Sénat fusionnées",
        lois,
        lois_creees,
        etapes,
        fusionnees,
    )
    return {
        "status": "ok",
        "lois": lois,
        "lois_creees": lois_creees,
        "etapes": etapes,
        "lois_senat_fusionnees": fusionnees,
    }


@shared_task(bind=True, max_retries=3, default_retry_delay=300, **DUREE_IMPORT_HISTORIQUE)
def importer_etapes_lois_legislatures_anterieures(self):
    """
    Même import pour les législatures closes. Une commission spéciale
    dissoute n'est plus au référentiel : l'étape reste sans nom de
    commission.

    Déclenchement : manuel uniquement, après le rattachement des scrutins de
    ces législatures ; relancer ensuite l'import de leurs rôles.

    Effets de bord : mêmes écritures, sur l'archive de chaque législature.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        noms_organes = _noms_organes_an()
        lois_creees = lois = etapes = fusionnees = 0
        for legislature in an.LEGISLATURES_ANTERIEURES:
            c, l, e, f = _importer_etapes(
                an.iter_dossiers_legislatifs(legislature), noms_organes, timezone.localdate()
            )
            lois_creees += c
            lois += l
            etapes += e
            fusionnees += f
    except ERREURS_RESEAU as exc:
        logger.warning(
            "importer_etapes_lois_legislatures_anterieures: erreur réseau, nouvelle "
            "tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_etapes_lois_legislatures_anterieures: %s lois traitées (dont %s créées), "
        "%s étapes, %s lois du Sénat fusionnées",
        lois,
        lois_creees,
        etapes,
        fusionnees,
    )
    return {
        "status": "ok",
        "lois": lois,
        "lois_creees": lois_creees,
        "etapes": etapes,
        "lois_senat_fusionnees": fusionnees,
    }
