import logging
from datetime import date, timedelta

import requests
from celery import shared_task

from apps.elus.models import Elu
from apps.elus.tasks import elu_depuis_senateur, mandat_le_plus_recent_par_matricule
from apps.partis.models import AppartenancePartis, Parti
from apps.partis.tasks import appartenance_depuis_histogroupe, parti_depuis_histogroupe
from apps.scrutins.models import Scrutin
from config.taches import DUREE_IMPORT_HISTORIQUE
from integrations import assemblee_nationale as an
from integrations import parlement_europeen as pe
from integrations import senat as sn

from .models import Vote

logger = logging.getLogger(__name__)

POSITION_PAR_CLE_DECOMPTE = {
    "pours": Vote.POSITION_POUR,
    "contres": Vote.POSITION_CONTRE,
    "abstentions": Vote.POSITION_ABSTENTION,
    "nonVotants": Vote.POSITION_ABSENT,
}

# Les archives de la 14e législature écrivent « pour »/« contre » au singulier.
# Sans ce repli explicite, `decompte.get()` renverrait None sans erreur et ces
# votes disparaîtraient en silence.
_CLE_DECOMPTE_ALIAS = {"pours": "pour", "contres": "contre"}


def _numero_siege(valeur):
    """Numéro de siège de la source (« 026 », 138) en entier, None s'il manque."""
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return None


def _booleen(valeur):
    """Booléen de la source (« true »/« false ») ; None s'il manque."""
    return {"true": True, "false": False}.get(str(valeur).lower())


# Votes par lot d'upsert : ligne par ligne, des millions de votes seraient
# bien trop lents.
TAILLE_LOT = 5000


def votes_depuis_scrutin(scrutin, identifiants_elus_connus):
    """
    `(identifiant_source_elu, position, siege, par_delegation)` des votants d'un scrutin AN connus
    de `identifiants_elus_connus`, les autres ignorés. Dans les archives
    anciennes, une catégorie sans votant peut valoir la chaîne « 0 » au lieu
    d'un objet : seuls les objets sont lus. Fonction pure.
    """
    resultats = []
    organe = (scrutin.get("ventilationVotes") or {}).get("organe") or {}
    groupes = an.comme_liste((organe.get("groupes") or {}).get("groupe"))
    for groupe in groupes:
        decompte = (groupe.get("vote") or {}).get("decompteNominatif") or {}
        for cle, position in POSITION_PAR_CLE_DECOMPTE.items():
            categorie = decompte.get(cle)
            if categorie is None and cle in _CLE_DECOMPTE_ALIAS:
                categorie = decompte.get(_CLE_DECOMPTE_ALIAS[cle])
            votants = an.comme_liste(categorie.get("votant")) if isinstance(categorie, dict) else []
            for votant in votants:
                identifiant_elu = an.texte(votant.get("acteurRef"))
                if identifiant_elu in identifiants_elus_connus:
                    resultats.append((
                        identifiant_elu,
                        position,
                        _numero_siege(votant.get("numPlace")),
                        _booleen(votant.get("parDelegation")),
                    ))
    return resultats


def _enregistrer_lot(lot):
    """
    Upsert d'un lot sur (elu, scrutin), qui met à jour la position, le siège, la délégation et
    `absence_deduite` d'une ligne existante.
    """
    Vote.objects.bulk_create(
        lot,
        update_conflicts=True,
        unique_fields=["elu", "scrutin"],
        update_fields=["position", "absence_deduite", "siege", "par_delegation"],
        batch_size=TAILLE_LOT,
    )
    return len(lot)


def _importer_votes_an(legislatures):
    """
    Upsert en masse des votes de chaque législature de `legislatures`, pour
    les élus et scrutins déjà en base. Renvoie (votes, scrutins ignorés car
    absents). Les erreurs réseau remontent à la tâche.
    """
    identifiants_elus_connus = dict(Elu.objects.values_list("identifiant_source", "id"))
    scrutin_id_par_identifiant = dict(Scrutin.objects.values_list("identifiant_source", "id"))

    lot = []
    total_votes = 0
    scrutins_ignores = 0
    for legislature in legislatures:
        for scrutin in an.iter_scrutins(legislature):
            scrutin_id = scrutin_id_par_identifiant.get(an.texte(scrutin["uid"]))
            if scrutin_id is None:
                scrutins_ignores += 1
                continue
            for identifiant_elu, position, siege, par_delegation in votes_depuis_scrutin(
                scrutin, identifiants_elus_connus
            ):
                lot.append(
                    Vote(
                        elu_id=identifiants_elus_connus[identifiant_elu],
                        scrutin_id=scrutin_id,
                        position=position,
                        siege=siege,
                        par_delegation=par_delegation,
                    )
                )
                if len(lot) >= TAILLE_LOT:
                    total_votes += _enregistrer_lot(lot)
                    lot = []
    if lot:
        total_votes += _enregistrer_lot(lot)
    return total_votes, scrutins_ignores


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_votes_depuis_source(self):
    """
    Importe les votes de la législature AN en cours, pour les élus et
    scrutins déjà en base.

    Déclenchement : Celery Beat, chaque nuit, après l'import des élus et des
    scrutins ; ou manuel.

    Effets de bord : télécharge l'archive « scrutins » de l'AN ; upsert en
    masse de Vote sur (elu, scrutin), par lots. Une position corrigée par la
    source est mise à jour, jamais supprimée.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement ;
    un échec en cours de route se rattrape au passage suivant (upsert).
    """
    try:
        total_votes, scrutins_ignores = _importer_votes_an([an.LEGISLATURE])
    except requests.RequestException as exc:
        logger.warning(
            "importer_votes_depuis_source: erreur réseau, nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_votes_depuis_source: %s votes upsertés, %s scrutins ignorés (pas encore importés)",
        total_votes,
        scrutins_ignores,
    )
    return {"status": "ok", "votes": total_votes, "scrutins_ignores": scrutins_ignores}


@shared_task(bind=True, max_retries=3, default_retry_delay=300, **DUREE_IMPORT_HISTORIQUE)
def importer_votes_legislatures_anterieures(self):
    """
    Même import pour les législatures closes.

    Déclenchement : manuel uniquement, après l'import de leurs élus et
    scrutins.

    Effets de bord : télécharge l'archive « scrutins » de chaque
    législature ; upsert en masse de Vote. Aucune suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        total_votes, scrutins_ignores = _importer_votes_an(an.LEGISLATURES_ANTERIEURES)
    except requests.RequestException as exc:
        logger.warning(
            "importer_votes_legislatures_anterieures: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_votes_legislatures_anterieures: %s votes upsertés, %s scrutins ignorés "
        "(pas encore importés)",
        total_votes,
        scrutins_ignores,
    )
    return {"status": "ok", "votes": total_votes, "scrutins_ignores": scrutins_ignores}


POSITION_PAR_CODE_VOTE_SENAT = {
    "p": Vote.POSITION_POUR,
    "c": Vote.POSITION_CONTRE,
    "a": Vote.POSITION_ABSTENTION,
    "n": Vote.POSITION_ABSENT,
}


def votes_depuis_scrutin_senat(votes_json, identifiants_elus_connus):
    """
    `(identifiant_source_elu, position, siege, par_delegation)` des votants d'un scrutin du Sénat
    connus de `identifiants_elus_connus`. Fonction pure.
    """
    resultats = []
    for votant in votes_json:
        identifiant_elu = votant.get("matricule")
        position = POSITION_PAR_CODE_VOTE_SENAT.get(votant.get("vote"))
        if position is None or identifiant_elu not in identifiants_elus_connus:
            continue
        # Le Sénat ne publie pas les délégations : inconnu, pas False.
        resultats.append((identifiant_elu, position, _numero_siege(votant.get("siege")), None))
    return resultats


def _importer_senateur_ancien_a_la_volee(
    matricule,
    general_par_matricule,
    mandats_par_matricule,
    appartenances_par_matricule,
    sigle_vers_parti_id,
):
    """
    Crée un ancien sénateur qui a voté sur un scrutin importé, avec ses
    appartenances à des groupes, pour que son parti au jour du vote reste
    connu. Toujours hors mandat : un sénateur actif serait déjà en base.
    Renvoie l'id de l'élu, ou None si le matricule est inconnu.
    """
    general_row = general_par_matricule.get(matricule)
    if general_row is None:
        return None

    identifiant_source, defaults = elu_depuis_senateur(
        general_row, mandats_par_matricule.get(matricule), mandat_en_cours=False
    )
    elu, _ = Elu.objects.update_or_create(
        identifiant_source=identifiant_source, defaults=defaults
    )

    for row in appartenances_par_matricule.get(matricule, []):
        resultat_parti = parti_depuis_histogroupe(row)
        if resultat_parti is None:
            continue
        sigle, defaults_parti = resultat_parti
        parti_id = sigle_vers_parti_id.get(sigle)
        if parti_id is None:
            parti, _ = Parti.objects.update_or_create(sigle=sigle, defaults=defaults_parti)
            parti_id = parti.id
            sigle_vers_parti_id[sigle] = parti_id
        _, _, date_debut, date_fin = appartenance_depuis_histogroupe(row)
        if not date_debut:
            continue
        AppartenancePartis.objects.update_or_create(
            elu=elu, parti_id=parti_id, date_debut=date_debut, defaults={"date_fin": date_fin}
        )

    return elu.id


def _importer_votes_senat(sessions):
    """
    Pour chaque session : la liste des scrutins, puis les votes de chacun
    déjà en base ; les exports des sénateurs, mandats et groupes sont lus une
    seule fois, pour créer les anciens sénateurs rencontrés. Upsert en masse
    de Vote. Un scrutin sans export de votes (404, vote à main levée) est
    ignoré.
    """
    identifiants_elus_connus = dict(
        Elu.objects.filter(chambre="SENAT").values_list("identifiant_source", "id")
    )
    scrutin_id_par_identifiant = dict(
        Scrutin.objects.filter(chambre="SENAT").values_list("identifiant_source", "id")
    )

    general_par_matricule = {row["Matricule"]: row for row in sn.iter_senateurs()}
    # Dump vide : les votes s'importent quand même, seuls les anciens
    # sénateurs créés à la volée restent sans dates ; l'appelant échoue
    # ensuite (_echouer_si_dump_vide).
    try:
        mandats_par_matricule = mandat_le_plus_recent_par_matricule(
            sn.iter_mandats_senatoriaux()
        )
        dump_vide = None
    except sn.DumpSenatVide as exc:
        mandats_par_matricule = {}
        dump_vide = str(exc)
    appartenances_par_matricule = {}
    for row in sn.iter_appartenances_groupes():
        appartenances_par_matricule.setdefault(row["Matricule"], []).append(row)
    sigle_vers_parti_id = dict(Parti.objects.values_list("sigle", "id"))

    lot = []
    total_votes = 0
    scrutins_ignores = 0
    scrutins_sans_export_votes = 0
    elus_importes_a_la_volee = 0
    for session in sessions:
        for entree in sn.iter_scrutins_session(session):
            numero = entree["numero"]
            identifiant_source = f"senat-{session}-{numero}"
            scrutin_id = scrutin_id_par_identifiant.get(identifiant_source)
            if scrutin_id is None:
                scrutins_ignores += 1
                continue
            votes_json = sn.scrutin_votes(session, numero)
            if votes_json is None:
                scrutins_sans_export_votes += 1
                continue

            for votant in votes_json:
                matricule = votant.get("matricule")
                if not matricule or matricule in identifiants_elus_connus:
                    continue
                elu_id = _importer_senateur_ancien_a_la_volee(
                    matricule,
                    general_par_matricule,
                    mandats_par_matricule,
                    appartenances_par_matricule,
                    sigle_vers_parti_id,
                )
                if elu_id is not None:
                    identifiants_elus_connus[matricule] = elu_id
                    elus_importes_a_la_volee += 1

            for identifiant_elu, position, siege, par_delegation in votes_depuis_scrutin_senat(
                votes_json, identifiants_elus_connus
            ):
                lot.append(
                    Vote(
                        elu_id=identifiants_elus_connus[identifiant_elu],
                        scrutin_id=scrutin_id,
                        position=position,
                        siege=siege,
                        par_delegation=par_delegation,
                    )
                )
                if len(lot) >= TAILLE_LOT:
                    total_votes += _enregistrer_lot(lot)
                    lot = []
    if lot:
        total_votes += _enregistrer_lot(lot)

    return {
        "status": "ok",
        "votes": total_votes,
        "scrutins_ignores": scrutins_ignores,
        "scrutins_sans_export_votes": scrutins_sans_export_votes,
        "elus_importes_a_la_volee": elus_importes_a_la_volee,
        "dump_vide": dump_vide,
    }


def _echouer_si_dump_vide(resultat):
    """
    Fait échouer la tâche (sn.DumpSenatVide) si l'import s'est fait sans le
    dump : les votes sont enregistrés, l'échec reste visible.
    """
    if resultat["dump_vide"]:
        raise sn.DumpSenatVide(
            f"{resultat['dump_vide']} : {resultat['votes']} votes importés quand même, "
            f"{resultat['elus_importes_a_la_volee']} sénateurs anciens importés sans dates "
            "de mandat"
        )


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_votes_depuis_senat(self):
    """
    Importe les votes des sessions récentes du Sénat, pour les scrutins déjà
    en base. Un ancien sénateur qui a voté est créé à la volée : sans lui,
    les décomptes ne correspondraient pas aux totaux officiels.

    Déclenchement : Celery Beat, chaque nuit, après l'import des élus,
    partis et scrutins du Sénat ; ou manuel.

    Effets de bord : voir _importer_votes_senat.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement,
    pas sur un 404. Dump vide : votes importés puis échec, sans retry.
    """
    try:
        resultat = _importer_votes_senat(sn.SESSIONS)
    except requests.RequestException as exc:
        logger.warning(
            "importer_votes_depuis_senat: erreur réseau, nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_votes_depuis_senat: %s votes upsertés, %s scrutins ignorés (pas encore "
        "importés), %s sans export de votes (404), %s sénateurs \"ANCIEN\" importés à la volée",
        resultat["votes"],
        resultat["scrutins_ignores"],
        resultat["scrutins_sans_export_votes"],
        resultat["elus_importes_a_la_volee"],
    )
    _echouer_si_dump_vide(resultat)
    return resultat


@shared_task(bind=True, max_retries=3, default_retry_delay=300, **DUREE_IMPORT_HISTORIQUE)
def importer_votes_sessions_anterieures_senat(self):
    """
    Même import pour les sessions closes.

    Déclenchement : manuel uniquement, après l'import des scrutins de ces
    sessions.

    Effets de bord : voir _importer_votes_senat.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement,
    pas sur un 404.
    """
    try:
        resultat = _importer_votes_senat(sn.SESSIONS_ANTERIEURES)
    except requests.RequestException as exc:
        logger.warning(
            "importer_votes_sessions_anterieures_senat: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_votes_sessions_anterieures_senat: %s votes upsertés, %s scrutins ignorés "
        "(pas encore importés), %s sans export de votes (404), %s sénateurs \"ANCIEN\" importés "
        "à la volée",
        resultat["votes"],
        resultat["scrutins_ignores"],
        resultat["scrutins_sans_export_votes"],
        resultat["elus_importes_a_la_volee"],
    )
    _echouer_si_dump_vide(resultat)
    return resultat


def votes_depuis_decision_pe(decision, identifiants_elus_connus):
    """
    `(identifiant_source_elu, position)` des eurodéputés connus (« UE<id> »)
    dans les listes pour, contre et abstention d'un vote ; les élus des
    autres pays sont ignorés. Les absents sont calculés à part
    (votants_absents_par_complement). Fonction pure.
    """
    resultats = []
    listes_par_position = (
        (decision.get("had_voter_favor") or [], Vote.POSITION_POUR),
        (decision.get("had_voter_against") or [], Vote.POSITION_CONTRE),
        (decision.get("had_voter_abstention") or [], Vote.POSITION_ABSTENTION),
    )
    for votants, position in listes_par_position:
        for votant in votants:
            identifiant_elu = f"UE{votant.rsplit('/', maxsplit=1)[-1]}"
            if identifiant_elu in identifiants_elus_connus:
                resultats.append((identifiant_elu, position))
    return resultats


# Journal de progression, comme pour l'import des scrutins PE.
LOG_PROGRESSION_TOUTES_LES_SEANCES_PE = 5


def votants_absents_par_complement(
    decision, dates_debut_mandat_par_identifiant, identifiants_presents
):
    """
    Eurodéputés français en mandat à la date du vote mais absents des trois
    listes : une absence déduite, pas une donnée de la source, qui n'en
    publie aucune. Le site doit le dire. Un élu entré en fonction après le
    vote n'est jamais compté absent. Fonction pure.
    """
    date_scrutin = decision["activity_start_date"][:10]
    return [
        identifiant
        for identifiant, date_debut_mandat in dates_debut_mandat_par_identifiant.items()
        if identifiant not in identifiants_presents and date_debut_mandat <= date_scrutin
    ]


def _importer_votes_pe(
    seances,
    identifiants_elus_connus,
    scrutin_id_par_identifiant,
    dates_debut_mandat_par_identifiant,
):
    """
    Upsert en masse des votes de chaque décision des `seances` dont le
    scrutin est en base, absences déduites comprises. Renvoie (votes,
    scrutins ignorés).
    """
    lot = []
    total_votes = 0
    scrutins_ignores = 0
    for index, seance in enumerate(seances, start=1):
        for item in pe.iter_items_vote(seance["activity_id"]):
            for decision_ref in item.get("consists_of") or []:
                decision_id = decision_ref.rsplit("/", maxsplit=1)[-1]
                decision = pe.decision_vote(decision_id)
                if decision is None:
                    scrutins_ignores += 1
                    continue
                identifiant_scrutin = f"UE-{decision['activity_id']}"
                scrutin_id = scrutin_id_par_identifiant.get(identifiant_scrutin)
                if scrutin_id is None:
                    scrutins_ignores += 1
                    continue
                # absence_deduite distingue l'absence calculée des positions
                # fournies par la source.
                votes_decision = [
                    (identifiant, position, False)
                    for identifiant, position in votes_depuis_decision_pe(
                        decision, identifiants_elus_connus
                    )
                ]
                identifiants_presents = {identifiant for identifiant, _, _ in votes_decision}
                votes_decision += [
                    (identifiant, Vote.POSITION_ABSENT, True)
                    for identifiant in votants_absents_par_complement(
                        decision, dates_debut_mandat_par_identifiant, identifiants_presents
                    )
                ]
                for identifiant_elu, position, absence_deduite in votes_decision:
                    lot.append(
                        Vote(
                            elu_id=identifiants_elus_connus[identifiant_elu],
                            scrutin_id=scrutin_id,
                            position=position,
                            absence_deduite=absence_deduite,
                        )
                    )
                    if len(lot) >= TAILLE_LOT:
                        total_votes += _enregistrer_lot(lot)
                        lot = []
        if index % LOG_PROGRESSION_TOUTES_LES_SEANCES_PE == 0:
            logger.info(
                "_importer_votes_pe: %s séances traitées (%s votes upsertés, %s scrutins "
                "ignorés jusqu'ici)",
                index,
                total_votes,
                scrutins_ignores,
            )
    if lot:
        total_votes += _enregistrer_lot(lot)
    return total_votes, scrutins_ignores


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_votes_depuis_parlement_europeen(self):
    """
    Importe les votes récents des eurodéputés français (fenêtre glissante),
    pour les scrutins déjà en base.

    Déclenchement : Celery Beat, chaque jour, après l'import des élus et des
    scrutins PE ; ou manuel.

    Effets de bord : relit l'API du Parlement (séances, items, décisions) ;
    upsert en masse de Vote, absences déduites comprises. Une position
    corrigée est mise à jour, jamais supprimée.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        identifiants_elus_connus = dict(
            Elu.objects.filter(chambre="UE").values_list("identifiant_source", "id")
        )
        scrutin_id_par_identifiant = dict(
            Scrutin.objects.filter(chambre="UE").values_list("identifiant_source", "id")
        )
        dates_debut_mandat_par_identifiant = {
            identifiant: date_debut.isoformat()
            for identifiant, date_debut in Elu.objects.filter(chambre="UE").values_list(
                "identifiant_source", "date_debut_mandat"
            )
            if date_debut is not None
        }
        depuis = max(
            pe.DEBUT_10E_MANDATURE, date.today() - timedelta(days=pe.FENETRE_GLISSANTE_JOURS)
        )
        total_votes, scrutins_ignores = _importer_votes_pe(
            pe.iter_seances_depuis(depuis),
            identifiants_elus_connus,
            scrutin_id_par_identifiant,
            dates_debut_mandat_par_identifiant,
        )
    except requests.RequestException as exc:
        logger.warning(
            "importer_votes_depuis_parlement_europeen: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_votes_depuis_parlement_europeen: %s votes upsertés, %s scrutins ignorés "
        "(pas encore importés ou vote non nominatif)",
        total_votes,
        scrutins_ignores,
    )
    return {"status": "ok", "votes": total_votes, "scrutins_ignores": scrutins_ignores}


@shared_task(bind=True, max_retries=3, default_retry_delay=300, **DUREE_IMPORT_HISTORIQUE)
def importer_votes_historique_parlement_europeen(self, annee_depart=None):
    """
    Même import sur toute la mandature, ou depuis le 1er janvier de
    `annee_depart`, après l'import historique des scrutins.

    Déclenchement : manuel uniquement ; relançable sans doublon.

    Effets de bord : ceux de l'import quotidien, sur toute la période.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        identifiants_elus_connus = dict(
            Elu.objects.filter(chambre="UE").values_list("identifiant_source", "id")
        )
        scrutin_id_par_identifiant = dict(
            Scrutin.objects.filter(chambre="UE").values_list("identifiant_source", "id")
        )
        dates_debut_mandat_par_identifiant = {
            identifiant: date_debut.isoformat()
            for identifiant, date_debut in Elu.objects.filter(chambre="UE").values_list(
                "identifiant_source", "date_debut_mandat"
            )
            if date_debut is not None
        }
        depuis = pe.DEBUT_10E_MANDATURE
        if annee_depart:
            depuis = max(depuis, date(annee_depart, 1, 1))
        total_votes, scrutins_ignores = _importer_votes_pe(
            pe.iter_seances_depuis(depuis),
            identifiants_elus_connus,
            scrutin_id_par_identifiant,
            dates_debut_mandat_par_identifiant,
        )
    except requests.RequestException as exc:
        logger.warning(
            "importer_votes_historique_parlement_europeen: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_votes_historique_parlement_europeen: %s votes upsertés, %s scrutins ignorés "
        "(pas encore importés ou vote non nominatif)",
        total_votes,
        scrutins_ignores,
    )
    return {"status": "ok", "votes": total_votes, "scrutins_ignores": scrutins_ignores}
