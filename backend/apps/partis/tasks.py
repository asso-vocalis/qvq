import logging
import re
from datetime import date

import requests
from celery import shared_task
from django.db import IntegrityError

from apps.elus.models import Elu
from apps.elus.tasks import _mandat_assemblee_legislature
from config.taches import DUREE_IMPORT_HISTORIQUE
from integrations import assemblee_nationale as an
from integrations import parlement_europeen as pe
from integrations import senat as sn

from .models import AppartenancePartis, Parti

logger = logging.getLogger(__name__)

# Position gauche-droite (-100 à 100) des groupes connus, toutes chambres
# confondues : aucune source ne la fournit, c'est le classement usuel,
# appliqué à la création d'un parti puis réglable dans l'admin. Un sigle par
# entrée, sans rapprochement entre sigles d'une même famille politique.
POSITIONS_POLITIQUES_CONNUES = {
    # Gauche
    "LFI-NUPES": -90,
    "LFI-NFP": -90,
    "LFI": -90,
    "GDR-NUPES": -80,
    "GDR": -80,
    "PCF": -80,
    "CRCE-K": -80,
    "CRC": -80,  # Sénat, code interne, cf. AN "GDR"/"CRCE-K"
    "EcoS": -55,
    "ECOLO-NUPES": -55,
    "ECOLO": -55,
    "EELV": -55,
    "Les Écologistes": -55,  # UE
    "GEST": -55,  # Sénat, code interne, cf. AN "EcoS"
    "SOC": -40,
    "PS": -40,
    "SER": -40,
    "Place publique": -35,  # UE
    "RDSE": -15,
    "LIOT": -5,
    # Centre
    "Dem": 5,
    "MoDem": 5,
    "MODEM": 5,  # UE, casse différente de la source Parlement européen
    "RDPI": 10,
    "RE": 10,
    "EPR": 10,
    "REN": 10,
    "LREM": 10,  # Sénat, code interne, cf. AN "RDPI"/"RE"
    "HOR": 15,
    "Horizons": 15,
    "UC": 15,
    "UDI": 20,
    "RTLI": 20,  # Sénat
    # Droite
    "LR": 45,
    "DR": 45,
    "UMP": 45,  # Sénat, code interne, cf. AN "LR"
    "RN": 85,
    "UDR": 90,
    "Reconquête": 90,
    "R": 90,  # UE, sigle court pour Reconquête!
    # Non inscrits : sans groupe, au centre.
    "NI": 0,
}


def _appliquer_position_politique_connue(parti, sigle, cree):
    """
    Position politique connue d'un parti tout juste créé (`cree`) ; jamais
    sur un parti existant, pour ne pas écraser un réglage de l'admin.
    """
    if cree and sigle in POSITIONS_POLITIQUES_CONNUES:
        parti.position_politique = POSITIONS_POLITIQUES_CONNUES[sigle]
        parti.save(update_fields=["position_politique"])


# Couleur des sigles du Sénat et du Parlement européen, dont la source n'en
# donne aucune : celle de la même famille à l'AN, jamais une couleur inventée.
# Un sigle sans correspondance sûre reste gris, réglable dans l'admin.
COULEURS_CONNUES = {
    "UMP": "#4565AD",  # Sénat, cf. AN "LR"
    "LREM": "#61468F",  # Sénat, cf. AN "RE"
    "CRC": "#830E21",  # Sénat, cf. AN "GDR"
    "GEST": "#77AA79",  # Sénat, cf. AN "EcoS"
    "LFI": "#C00D0D",  # UE, cf. AN "LFI-NFP"
    "Les Écologistes": "#77AA79",  # UE, cf. AN "EcoS"
    "PS": "#F5B4CE",  # UE, cf. AN "SOC"
    "R": "#3367A7",  # UE (Reconquête!), cf. AN "UDR"
    "UDI": "#94B7E1",  # UE, cf. AN "UDI-AGIR"
}


def _appliquer_couleur_connue(parti, sigle, cree):
    """Couleur connue d'un parti tout juste créé, même règle que la position."""
    if cree and sigle in COULEURS_CONNUES:
        parti.couleur = COULEURS_CONNUES[sigle]
        parti.save(update_fields=["couleur"])


def parti_depuis_organe(organe):
    """
    `(sigle, defaults)` d'un groupe parlementaire AN (organe « GP »), None
    pour tout autre organe (commission, délégation...).
    """
    if organe.get("codeType") != "GP":
        return None
    sigle = an.texte(organe.get("libelleAbrege")) or an.texte(organe.get("uid"))
    defaults = {
        "nom": organe.get("libelle") or sigle,
        "identifiant_an": an.texte(organe.get("uid")) or "",
        # Couleur officielle du groupe, fournie par la source.
        "couleur": organe.get("couleurAssociee") or "#CCCCCC",
    }
    return sigle, defaults


def _qualite(mandat):
    """
    Fonction dans le groupe, accordée quand la source le fait. Ses libellés
    précèdent le nom du groupe (« Présidente du », « Apparentée au ») : le
    dernier mot de liaison est retiré pour garder la fonction seule.
    """
    qualites = mandat.get("infosQualite") or {}
    libelle = an.texte(qualites.get("libQualiteSex")) or an.texte(qualites.get("libQualite")) or ""
    return re.sub(r"\s+(du|au|de la|de l')$", "", libelle.strip())


def appartenances_depuis_acteur(acteur):
    """
    `(identifiant_source_elu, organe_ref, date_debut, date_fin, qualite)` de chaque
    appartenance d'un député à un groupe : plusieurs en cas de changement de
    groupe. `qualite` : fonction dans le groupe, accordée (« Présidente »),
    vide si la source ne la donne pas. Fonction pure.
    """
    identifiant_source_elu = an.texte(acteur["uid"])
    resultats = []
    for mandat in an.comme_liste((acteur.get("mandats") or {}).get("mandat")):
        if mandat.get("typeOrgane") != "GP":
            continue
        organe_ref = an.texte((mandat.get("organes") or {}).get("organeRef"))
        if not organe_ref:
            continue
        resultats.append(
            (identifiant_source_elu, organe_ref, mandat.get("dateDebut"), mandat.get("dateFin"), _qualite(mandat))
        )
    return resultats


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_partis_depuis_source(self):
    """
    Importe les groupes parlementaires de l'AN et les appartenances des
    députés.

    Déclenchement : Celery Beat, chaque nuit, après l'import des élus ; ou
    manuel. Un député absent de la base est ignoré et compté.

    Effets de bord : télécharge l'archive des acteurs actifs ; upsert de
    Parti (sigle) et d'AppartenancePartis (elu, parti, date_debut). Une
    appartenance qui se termine est mise à jour, jamais supprimée.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        organe_ref_vers_parti_id = {}
        partis_crees = partis_maj = 0
        for organe in an.iter_organes():
            resultat = parti_depuis_organe(organe)
            if resultat is None:
                continue
            sigle, defaults = resultat
            parti, cree = Parti.objects.update_or_create(sigle=sigle, defaults=defaults)
            _appliquer_position_politique_connue(parti, sigle, cree)
            _appliquer_couleur_connue(parti, sigle, cree)
            organe_ref_vers_parti_id[an.texte(organe.get("uid"))] = parti.id
            partis_crees += cree
            partis_maj += not cree

        appartenances_crees = appartenances_maj = appartenances_ignorees = 0
        for acteur in an.iter_acteurs():
            for identifiant_elu, organe_ref, date_debut, date_fin, qualite in appartenances_depuis_acteur(acteur):
                parti_id = organe_ref_vers_parti_id.get(organe_ref)
                if parti_id is None or not date_debut:
                    appartenances_ignorees += 1
                    continue
                try:
                    elu = Elu.objects.get(identifiant_source=identifiant_elu)
                except Elu.DoesNotExist:
                    appartenances_ignorees += 1
                    continue
                _, cree = AppartenancePartis.objects.update_or_create(
                    elu=elu,
                    parti_id=parti_id,
                    date_debut=date_debut,
                    defaults={"date_fin": date_fin, "qualite": qualite},
                )
                appartenances_crees += cree
                appartenances_maj += not cree
    except requests.RequestException as exc:
        logger.warning(
            "importer_partis_depuis_source: erreur réseau, nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_partis_depuis_source: partis %s créés / %s mis à jour ; "
        "appartenances %s créées / %s mises à jour / %s ignorées",
        partis_crees,
        partis_maj,
        appartenances_crees,
        appartenances_maj,
        appartenances_ignorees,
    )
    return {
        "status": "ok",
        "partis_crees": partis_crees,
        "partis_maj": partis_maj,
        "appartenances_crees": appartenances_crees,
        "appartenances_maj": appartenances_maj,
        "appartenances_ignorees": appartenances_ignorees,
    }


NATIONAL_POLITICAL_GROUP = "def/ep-entities/NATIONAL_POLITICAL_GROUP"


def parti_national_depuis_membership(organisation):
    """
    `(sigle, defaults)` du parti national d'un eurodéputé : le code court de
    la source s'il existe, sinon le libellé, tronqué à 20 caractères. Pas de
    rapprochement avec un sigle AN ou Sénat écrit autrement. None pour
    « Sans parti » : aucun Parti de ce nom, l'élu reste sans appartenance.
    Fonction pure.
    """
    label = organisation.get("label") or ""
    if label.strip().lower() == "sans parti":
        return None
    code_court = organisation.get("isVersionOf")
    sigle_candidat = code_court.rsplit("/", maxsplit=1)[-1] if code_court else label[:20]
    nom = (organisation.get("altLabel") or {}).get("fr") or label
    return sigle_candidat, {"nom": nom}


def _appartenances_nationales_depuis_mep(detail):
    """
    Appartenances d'un eurodéputé à un parti national commencées pendant la
    mandature en cours : son historique remonte parfois à des mandats
    anciens sans rapport. Les changements de parti en cours de mandature
    sont gardés. Fonction pure.
    """
    debut_mandature = pe.DEBUT_10E_MANDATURE.isoformat()
    return [
        membership
        for membership in detail.get("hasMembership", [])
        if membership.get("membershipClassification") == NATIONAL_POLITICAL_GROUP
        and (membership.get("memberDuring") or {}).get("startDate", "") >= debut_mandature
    ]


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_partis_depuis_parlement_europeen(self):
    """
    Importe le parti national de chaque eurodéputé français (pas son groupe
    européen), en réutilisant un Parti de même sigle, sans la casse.

    Un sigle inconnu dont le nom existe déjà sous un autre sigle (Parti.nom
    est unique) réutilise ce parti plutôt que d'échouer.

    Déclenchement : Celery Beat, chaque jour, après l'import des élus PE ;
    ou manuel.

    Effets de bord : une requête par eurodéputé en base, plus une par parti
    national distinct ; upsert de Parti et d'AppartenancePartis. Aucune
    suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        organisations_par_id = {}
        sigle_lower_vers_parti_id = {
            sigle.lower(): parti_id
            for sigle, parti_id in Parti.objects.values_list("sigle", "id")
        }
        partis_crees = partis_maj = partis_reconcilies_par_nom = 0
        appartenances_crees = appartenances_maj = appartenances_ignorees = 0

        for elu in Elu.objects.filter(chambre="UE"):
            identifiant_numerique = elu.identifiant_source.removeprefix("UE")
            detail = pe.mep_detail(identifiant_numerique)
            for membership in _appartenances_nationales_depuis_mep(detail):
                organisation_id = membership.get("organization")
                if not organisation_id:
                    appartenances_ignorees += 1
                    continue
                organisation = organisations_par_id.get(organisation_id)
                if organisation is None:
                    organisation = pe.corporate_body(organisation_id.rsplit("/", maxsplit=1)[-1])
                    organisations_par_id[organisation_id] = organisation

                resultat_parti = parti_national_depuis_membership(organisation)
                if resultat_parti is None:
                    appartenances_ignorees += 1
                    continue
                sigle_candidat, defaults_parti = resultat_parti
                parti_id = sigle_lower_vers_parti_id.get(sigle_candidat.lower())
                if parti_id is None:
                    try:
                        parti, cree = Parti.objects.update_or_create(
                            sigle=sigle_candidat, defaults=defaults_parti
                        )
                    except IntegrityError:
                        # Sigle inconnu mais nom déjà pris (Parti.nom est
                        # unique) : c'est le même parti, sous un autre sigle.
                        parti = Parti.objects.get(nom=defaults_parti["nom"])
                        cree = False
                        partis_reconcilies_par_nom += 1
                    _appliquer_position_politique_connue(parti, sigle_candidat, cree)
                    _appliquer_couleur_connue(parti, sigle_candidat, cree)
                    parti_id = parti.id
                    sigle_lower_vers_parti_id[sigle_candidat.lower()] = parti_id
                    partis_crees += cree
                    partis_maj += not cree

                date_debut = membership.get("memberDuring", {}).get("startDate")
                if not date_debut:
                    appartenances_ignorees += 1
                    continue
                date_fin = membership.get("memberDuring", {}).get("endDate")
                _, cree = AppartenancePartis.objects.update_or_create(
                    elu=elu,
                    parti_id=parti_id,
                    date_debut=date_debut,
                    defaults={"date_fin": date_fin},
                )
                appartenances_crees += cree
                appartenances_maj += not cree
    except requests.RequestException as exc:
        logger.warning(
            "importer_partis_depuis_parlement_europeen: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_partis_depuis_parlement_europeen: partis %s créés / %s mis à jour "
        "(dont %s réconciliés par nom, sigle PE sans correspondance) ; "
        "appartenances %s créées / %s mises à jour / %s ignorées",
        partis_crees,
        partis_maj,
        partis_reconcilies_par_nom,
        appartenances_crees,
        appartenances_maj,
        appartenances_ignorees,
    )
    return {
        "status": "ok",
        "partis_crees": partis_crees,
        "partis_maj": partis_maj,
        "partis_reconcilies_par_nom": partis_reconcilies_par_nom,
        "appartenances_crees": appartenances_crees,
        "appartenances_maj": appartenances_maj,
        "appartenances_ignorees": appartenances_ignorees,
    }


@shared_task(bind=True, max_retries=3, default_retry_delay=300, **DUREE_IMPORT_HISTORIQUE)
def importer_partis_legislatures_anterieures(self):
    """
    Complète groupes et appartenances pour les députés des législatures
    closes, avec tout leur historique d'appartenance : sans risque, les
    appartenances s'ajoutent sans rien écraser. Seuls les groupes
    effectivement référencés sont créés. Un sigle ancien incohérent dont le
    nom existe déjà réutilise ce parti (compté à part).

    Déclenchement : manuel uniquement, après l'import des élus de ces
    législatures.

    Effets de bord : télécharge une fois l'archive historique des acteurs ;
    upsert de Parti et d'AppartenancePartis.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        organes_par_ref = {
            an.texte(organe.get("uid")): organe for organe in an.iter_organes_toutes_legislatures()
        }

        organe_ref_vers_parti_id = {}
        partis_crees = partis_maj = partis_reconcilies_par_nom = 0
        appartenances_crees = appartenances_maj = appartenances_ignorees = 0

        for acteur in an.iter_acteurs_toutes_legislatures():
            if not any(
                _mandat_assemblee_legislature(acteur, legislature)
                for legislature in an.LEGISLATURES_ANTERIEURES
            ):
                continue
            for identifiant_elu, organe_ref, date_debut, date_fin, qualite in appartenances_depuis_acteur(acteur):
                parti_id = organe_ref_vers_parti_id.get(organe_ref)
                if parti_id is None:
                    organe = organes_par_ref.get(organe_ref)
                    resultat = parti_depuis_organe(organe) if organe else None
                    if resultat is None:
                        appartenances_ignorees += 1
                        continue
                    sigle, defaults = resultat
                    try:
                        parti, cree = Parti.objects.update_or_create(sigle=sigle, defaults=defaults)
                    except IntegrityError:
                        # Un ancien organe peut porter un sigle incohérent
                        # (le nom complet) : même parti que celui de ce nom.
                        parti = Parti.objects.get(nom=defaults["nom"])
                        cree = False
                        partis_reconcilies_par_nom += 1
                    _appliquer_position_politique_connue(parti, sigle, cree)
                    _appliquer_couleur_connue(parti, sigle, cree)
                    parti_id = parti.id
                    organe_ref_vers_parti_id[organe_ref] = parti_id
                    partis_crees += cree
                    partis_maj += not cree

                if not date_debut:
                    appartenances_ignorees += 1
                    continue
                try:
                    elu = Elu.objects.get(identifiant_source=identifiant_elu)
                except Elu.DoesNotExist:
                    appartenances_ignorees += 1
                    continue
                _, cree = AppartenancePartis.objects.update_or_create(
                    elu=elu,
                    parti_id=parti_id,
                    date_debut=date_debut,
                    defaults={"date_fin": date_fin, "qualite": qualite},
                )
                appartenances_crees += cree
                appartenances_maj += not cree
    except requests.RequestException as exc:
        logger.warning(
            "importer_partis_legislatures_anterieures: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_partis_legislatures_anterieures: partis %s créés / %s mis à jour "
        "(dont %s réconciliés par nom, sigle source incohérent) ; "
        "appartenances %s créées / %s mises à jour / %s ignorées",
        partis_crees,
        partis_maj,
        partis_reconcilies_par_nom,
        appartenances_crees,
        appartenances_maj,
        appartenances_ignorees,
    )
    return {
        "status": "ok",
        "partis_crees": partis_crees,
        "partis_maj": partis_maj,
        "partis_reconcilies_par_nom": partis_reconcilies_par_nom,
        "appartenances_crees": appartenances_crees,
        "appartenances_maj": appartenances_maj,
        "appartenances_ignorees": appartenances_ignorees,
    }


def parti_depuis_histogroupe(row):
    """
    `(sigle, defaults)` d'un groupe du Sénat, sans couleur : la source n'en
    donne pas, et un ré-import ne doit pas écraser celle de l'admin. None
    sans code de groupe. Fonction pure.
    """
    sigle = row.get("Code_du_groupe_politique")
    if not sigle:
        return None
    defaults = {"nom": row.get("Nom_court_du_groupe_politique") or sigle}
    return sigle, defaults


def appartenance_depuis_histogroupe(row, aujourd_hui=None):
    """
    `(identifiant_source_elu, sigle, date_debut, date_fin)` d'une ligne
    d'historique de groupe du Sénat ; `date_debut` peut manquer pour une
    appartenance très ancienne (l'appelant l'ignore). Une date de fin future
    devient None : la source en donne parfois une à une appartenance en
    cours, que le site, qui repère l'appartenance actuelle par `date_fin`
    nulle, ne compterait plus. Fonction pure.
    """
    date_fin = sn.date_depuis_export(row.get("Date_de_fin_d_appartenance"))
    if date_fin and date_fin > (aujourd_hui or date.today()):
        date_fin = None
    return (
        row["Matricule"],
        row.get("Code_du_groupe_politique"),
        sn.date_depuis_export(row.get("Date_de_debut_d_appartenance")),
        date_fin,
    )


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_partis_depuis_senat(self):
    """
    Importe les groupes du Sénat (même table que l'AN : un sigle identique
    désigne le même parti) et les appartenances des sénateurs.

    Déclenchement : Celery Beat, chaque nuit, après l'import des élus du
    Sénat ; ou manuel. Un sénateur absent de la base est ignoré et compté.

    Effets de bord : télécharge ODSEN_HISTOGROUPES (sinon le dump, voir
    sn._json_ou_dump) ; upsert de Parti, sans jamais réécrire sa couleur, et
    d'AppartenancePartis. Les lignes sans date de début sont ignorées.
    Supprime les appartenances d'un sénateur présent dans la source qu'elle
    ne contient plus : le Sénat retire par exemple l'appartenance provisoire
    « aucun groupe » d'un renouvellement une fois les groupes constitués.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        sigle_vers_parti_id = {}
        partis_crees = partis_maj = 0
        appartenances_crees = appartenances_maj = appartenances_ignorees = 0
        appartenances_vues = set()

        for row in sn.iter_appartenances_groupes():
            resultat_parti = parti_depuis_histogroupe(row)
            if resultat_parti is None:
                appartenances_ignorees += 1
                continue
            sigle, defaults = resultat_parti
            parti_id = sigle_vers_parti_id.get(sigle)
            if parti_id is None:
                parti, cree = Parti.objects.update_or_create(sigle=sigle, defaults=defaults)
                _appliquer_position_politique_connue(parti, sigle, cree)
                _appliquer_couleur_connue(parti, sigle, cree)
                parti_id = parti.id
                sigle_vers_parti_id[sigle] = parti_id
                partis_crees += cree
                partis_maj += not cree

            identifiant_elu, _, date_debut, date_fin = appartenance_depuis_histogroupe(row)
            if not date_debut:
                appartenances_ignorees += 1
                continue
            try:
                elu = Elu.objects.get(identifiant_source=identifiant_elu)
            except Elu.DoesNotExist:
                appartenances_ignorees += 1
                continue
            appartenance, cree = AppartenancePartis.objects.update_or_create(
                elu=elu,
                parti_id=parti_id,
                date_debut=date_debut,
                defaults={"date_fin": date_fin},
            )
            appartenances_vues.add((elu.id, appartenance.id))
            appartenances_crees += cree
            appartenances_maj += not cree
    except requests.RequestException as exc:
        logger.warning(
            "importer_partis_depuis_senat: erreur réseau, nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    # Après la lecture complète seulement : une erreur réseau en cours de
    # route ne doit rien supprimer.
    appartenances_supprimees, _ = (
        AppartenancePartis.objects.filter(
            elu_id__in={elu_id for elu_id, _ in appartenances_vues}, elu__chambre="SENAT"
        )
        .exclude(id__in=[appartenance_id for _, appartenance_id in appartenances_vues])
        .delete()
    )

    logger.info(
        "importer_partis_depuis_senat: partis %s créés / %s mis à jour ; "
        "appartenances %s créées / %s mises à jour / %s ignorées / %s supprimées",
        partis_crees,
        partis_maj,
        appartenances_crees,
        appartenances_maj,
        appartenances_ignorees,
        appartenances_supprimees,
    )
    return {
        "status": "ok",
        "partis_crees": partis_crees,
        "partis_maj": partis_maj,
        "appartenances_crees": appartenances_crees,
        "appartenances_maj": appartenances_maj,
        "appartenances_ignorees": appartenances_ignorees,
        "appartenances_supprimees": appartenances_supprimees,
    }
