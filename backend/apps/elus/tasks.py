import hashlib
import logging
import re
from datetime import timedelta

import requests
from celery import shared_task
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from config.taches import DUREE_IMPORT_HISTORIQUE
from integrations import assemblee_nationale as an
from integrations import parlement_europeen as pe
from integrations import photos
from integrations import senat as sn
from integrations import wikidata

from .models import (
    Collaborateur,
    Commission,
    Elu,
    GroupeParlementaire,
    MembreCommission,
    MembreGroupe,
    PhotoElu,
)

logger = logging.getLogger(__name__)


def _clore_mandats_absents(chambre, identifiants_actifs):
    """
    Passe à `mandat_en_cours=False` les élus de `chambre` encore en mandat
    mais absents de `identifiants_actifs` (non réélus, démissionnaires...) :
    sans cela, un élu sorti de la source resterait en fonction pour toujours.
    Ne fait rien si `identifiants_actifs` est vide : une source vide ou
    changée ne doit pas clore toute une chambre. Rien n'est supprimé.
    Renvoie le nombre d'élus clos.
    """
    if not identifiants_actifs:
        return 0
    return (
        Elu.objects.filter(chambre=chambre, mandat_en_cours=True)
        .exclude(identifiant_source__in=identifiants_actifs)
        .update(mandat_en_cours=False)
    )


def _mandat_assemblee(acteur):
    """Le mandat « ASSEMBLEE » d'un acteur : circonscription et dates de son mandat de député."""
    for mandat in an.comme_liste((acteur.get("mandats") or {}).get("mandat")):
        if mandat.get("typeOrgane") == "ASSEMBLEE":
            return mandat
    return None


def _mandat_assemblee_legislature(acteur, legislature):
    """
    Le mandat « ASSEMBLEE » de la `legislature` demandée : l'archive
    historique en compte un par législature où l'acteur a siégé. Fonction
    pure.
    """
    for mandat in an.comme_liste((acteur.get("mandats") or {}).get("mandat")):
        if mandat.get("typeOrgane") == "ASSEMBLEE" and an.texte(mandat.get("legislature")) == legislature:
            return mandat
    return None


def _lieu_election(mandat_assemblee):
    return (mandat_assemblee.get("election") or {}).get("lieu") or {}


def _circonscription(mandat_assemblee):
    lieu = _lieu_election(mandat_assemblee)
    departement = lieu.get("departement")
    num_circo = lieu.get("numCirco")
    if not departement:
        return ""
    if num_circo:
        return f"{departement} ({num_circo}e circonscription)"
    return departement


# Libellés de département des sources élus qui diffèrent de ceux des contours
# (Circonscription.departement_nom) : Elu.departement_nom doit leur être
# identique pour que « Trouver mes élus » retrouve l'élu. Saint-Barthélemy et
# Saint-Martin gardent le leur (un sénateur par île, voir TerritoireSenatorial).
_ALIAS_DEPARTEMENT = {
    "Réunion": "La Réunion",
    "Alpes de Haute-Provence": "Alpes-de-Haute-Provence",
    "Polynésie Française": "Polynésie française",
    "Iles Wallis et Futuna": "Wallis-et-Futuna",
}


def normaliser_departement(nom):
    """Libellé de département aligné sur celui des contours (_ALIAS_DEPARTEMENT)."""
    return _ALIAS_DEPARTEMENT.get(nom, nom)


def _departement_nom_et_numero(mandat_assemblee):
    """Département et numéro de circonscription, clé de rapprochement avec Circonscription."""
    lieu = _lieu_election(mandat_assemblee)
    departement = normaliser_departement(lieu.get("departement") or "")
    num_circo = lieu.get("numCirco")
    return departement, int(num_circo) if num_circo else None


# Profession AN préfixée de son code de nomenclature (« (47) - Technicien ») :
# le code n'apprend rien au lecteur.
_RE_CODE_PROFESSION = re.compile(r"^\(\d+\)\s*-\s*")


def _profession_an(acteur):
    libelle = an.texte((acteur.get("profession") or {}).get("libelleCourant")) or ""
    return _RE_CODE_PROFESSION.sub("", libelle).strip()


def lieu_de_naissance(ville, departement, pays):
    """
    « Ville (Département) », ou « Ville (Pays) » hors de France ; ce qui
    manque est omis plutôt qu'affiché vide. Fonction pure.
    """
    ville, departement, pays = (v.strip() if v else "" for v in (ville, departement, pays))
    precision = pays if pays and pays != "France" else departement
    if ville and precision and precision != ville:
        return f"{ville} ({precision})"
    return ville or precision


def _email_an(acteur):
    for adresse in an.comme_liste((acteur.get("adresses") or {}).get("adresse")):
        valeur = an.texte(adresse.get("valElec")) or ""
        if adresse.get("typeLibelle") == "Mèl" and "@" in valeur:
            return valeur.strip()
    return ""


def elu_depuis_acteur(acteur):
    """
    `(identifiant_source, defaults)` d'un député de l'archive des acteurs
    actifs, ou None sans mandat « ASSEMBLEE » exploitable (remplaçant sans
    siège) : pas d'élu incomplet. Fonction pure.
    """
    mandat_assemblee = _mandat_assemblee(acteur)
    if mandat_assemblee is None:
        return None
    etat_civil = acteur["etatCivil"]
    ident = etat_civil["ident"]
    naissance = etat_civil.get("infoNaissance") or {}
    identifiant_source = an.texte(acteur["uid"])
    departement_nom, numero_circonscription = _departement_nom_et_numero(mandat_assemblee)
    defaults = {
        "nom": ident["nom"],
        "prenom": ident["prenom"],
        "chambre": "AN",
        "circonscription": _circonscription(mandat_assemblee),
        "departement_nom": departement_nom,
        "numero_circonscription": numero_circonscription,
        "date_debut_mandat": mandat_assemblee.get("dateDebut"),
        "date_fin_mandat": mandat_assemblee.get("dateFin"),
        # L'archive des acteurs actifs ne contient que des mandats en cours.
        "mandat_en_cours": True,
        "date_naissance": an.texte(naissance.get("dateNais")) or None,
        "lieu_naissance": lieu_de_naissance(
            an.texte(naissance.get("villeNais")),
            an.texte(naissance.get("depNais")),
            an.texte(naissance.get("paysNais")),
        ),
        "profession": _profession_an(acteur),
        "email": _email_an(acteur),
        "url_hatvp": an.texte(acteur.get("uri_hatvp")) or "",
        "url_photo_source": an.url_photo_depute(identifiant_source),
    }
    return identifiant_source, defaults


def commission_depuis_organe(organe):
    """
    `(identifiant_source, defaults)` d'une commission permanente de l'AN
    (organe `COMPER`), ou None pour tout autre organe. Fonction pure.
    """
    if organe.get("codeType") != "COMPER":
        return None
    return an.texte(organe["uid"]), {
        "chambre": "AN",
        "libelle": an.texte(organe.get("libelle")) or "",
        "libelle_abrege": an.texte(organe.get("libelleAbrege")) or "",
    }


def commissions_depuis_acteur(acteur):
    """
    `[(uid de la commission, qualité, date de début)]` des commissions
    permanentes en cours d'un député. La qualité suit le genre de l'élu
    (« Présidente ») quand la source la décline. Fonction pure.
    """
    resultat = []
    for mandat in an.comme_liste((acteur.get("mandats") or {}).get("mandat")):
        if mandat.get("typeOrgane") != "COMPER" or mandat.get("dateFin"):
            continue
        uid = an.texte((mandat.get("organes") or {}).get("organeRef"))
        if not uid:
            continue
        qualites = mandat.get("infosQualite") or {}
        qualite = an.texte(qualites.get("libQualiteSex")) or an.texte(qualites.get("libQualite")) or ""
        resultat.append((uid, qualite, mandat.get("dateDebut")))
    return resultat


def groupe_depuis_organe(organe):
    """
    `(identifiant_source, defaults)` d'un groupe d'études ou d'amitié, ou None
    pour tout autre organe. Fonction pure.
    """
    if organe.get("codeType") not in dict(GroupeParlementaire.TYPE_CHOICES):
        return None
    return an.texte(organe["uid"]), {
        "type": organe["codeType"],
        "libelle": an.texte(organe.get("libelle")) or "",
    }


def groupes_depuis_acteur(acteur):
    """
    `{uid du groupe: qualité}` des groupes d'études et d'amitié en cours d'un
    député. La source liste parfois deux fois le même groupe, comme membre et
    au bureau : la fonction au bureau l'emporte. Fonction pure.
    """
    groupes = {}
    for mandat in an.comme_liste((acteur.get("mandats") or {}).get("mandat")):
        if mandat.get("typeOrgane") not in dict(GroupeParlementaire.TYPE_CHOICES) or mandat.get("dateFin"):
            continue
        uid = an.texte((mandat.get("organes") or {}).get("organeRef"))
        if not uid or isinstance(uid, list):
            continue
        qualites = mandat.get("infosQualite") or {}
        qualite = an.texte(qualites.get("libQualiteSex")) or an.texte(qualites.get("libQualite")) or ""
        if groupes.get(uid, "").lower() in ("", "membre"):
            groupes[uid] = qualite
    return groupes


def collaborateurs_depuis_acteur(acteur):
    """
    Collaborateurs d'un député : dicts `civilite`, `prenom`, `nom`, sans
    doublon. Fonction pure.
    """
    bloc = (_mandat_assemblee(acteur) or {}).get("collaborateurs")
    # Sans collaborateur, la source donne parfois [null, null] au lieu d'un objet.
    lignes = bloc.get("collaborateur") if isinstance(bloc, dict) else None
    resultat = []
    for collaborateur in an.comme_liste(lignes):
        if not isinstance(collaborateur, dict):
            continue
        ligne = {
            "civilite": an.texte(collaborateur.get("qualite")) or "",
            "prenom": an.texte(collaborateur.get("prenom")) or "",
            "nom": an.texte(collaborateur.get("nom")) or "",
        }
        if ligne["nom"] and not collaborateur.get("dateFin") and ligne not in resultat:
            resultat.append(ligne)
    return resultat


def _remplacer_groupes_et_collaborateurs(groupes, groupes_par_identifiant, collaborateurs_par_identifiant):
    """
    Remplace les groupes d'études et d'amitié et les collaborateurs des
    députés par l'état courant de la source. Ne fait rien sans aucun député :
    une source vide ne doit pas effacer les données. Renvoie le nombre
    d'appartenances et de collaborateurs créés.
    """
    if not groupes_par_identifiant:
        return 0, 0
    with transaction.atomic():
        par_identifiant = {
            identifiant: GroupeParlementaire.objects.update_or_create(
                identifiant_source=identifiant, defaults=defaults
            )[0]
            for identifiant, defaults in groupes.items()
        }
        elus = dict(
            Elu.objects.filter(
                chambre="AN", identifiant_source__in=groupes_par_identifiant
            ).values_list("identifiant_source", "pk")
        )
        MembreGroupe.objects.all().delete()
        Collaborateur.objects.all().delete()
        GroupeParlementaire.objects.exclude(identifiant_source__in=groupes).delete()
        membres = MembreGroupe.objects.bulk_create(
            MembreGroupe(elu_id=elus[identifiant], groupe=par_identifiant[uid], qualite=qualite)
            for identifiant, appartenances in groupes_par_identifiant.items()
            if identifiant in elus
            for uid, qualite in appartenances.items()
            if uid in par_identifiant
        )
        collaborateurs = Collaborateur.objects.bulk_create(
            Collaborateur(elu_id=elus[identifiant], **ligne)
            for identifiant, lignes in collaborateurs_par_identifiant.items()
            if identifiant in elus
            for ligne in lignes
        )
    return len(membres), len(collaborateurs)


def _remplacer_commissions(chambre, commissions, membres_par_identifiant):
    """
    Remplace les commissions des élus de `chambre` par l'état courant de la
    source : upsert de `commissions` ({identifiant: defaults}), puis
    suppression et recréation des appartenances (la source ne publie pas
    l'historique). Une appartenance vers une commission inconnue est
    ignorée. Renvoie le nombre d'appartenances créées.
    """
    with transaction.atomic():
        par_identifiant = {
            identifiant: Commission.objects.update_or_create(
                identifiant_source=identifiant, defaults=defaults
            )[0]
            for identifiant, defaults in commissions.items()
        }
        elus = dict(
            Elu.objects.filter(
                chambre=chambre, identifiant_source__in=membres_par_identifiant
            ).values_list("identifiant_source", "pk")
        )
        MembreCommission.objects.filter(elu__chambre=chambre).delete()
        membres = [
            MembreCommission(
                elu_id=elus[identifiant],
                commission=par_identifiant[cle],
                qualite=qualite,
                date_debut=date_debut,
            )
            for identifiant, appartenances in membres_par_identifiant.items()
            if identifiant in elus
            for cle, qualite, date_debut in appartenances
            if cle in par_identifiant
        ]
        # Une même commission listée deux fois (deux qualités) : la première.
        uniques = {}
        for membre in membres:
            uniques.setdefault((membre.elu_id, membre.commission.pk), membre)
        MembreCommission.objects.bulk_create(uniques.values())
    return len(uniques)


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_elus_depuis_source(self):
    """
    Importe les députés en mandat depuis l'open data de l'Assemblée.

    Déclenchement : Celery Beat, chaque nuit, avant l'import des partis ; ou
    manuel.

    Effets de bord : télécharge l'archive des acteurs actifs (acteurs et
    organes, une seule fois) ; upsert d'Elu sur `identifiant_source`, avec
    biographie, contact et adresse de photo ; upsert des commissions
    permanentes et des groupes d'études et d'amitié, et remplacement des
    appartenances et des collaborateurs des députés (état courant). Un député sorti de la source reste en base
    (historique de ses votes) mais n'est plus en mandat
    (_clore_mandats_absents).

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement ;
    une erreur de format de la source remonte aussitôt.
    """
    try:
        crees = mis_a_jour = ignores = 0
        identifiants_actifs = set()
        commissions = {}
        membres_par_identifiant = {}
        groupes = {}
        groupes_par_identifiant = {}
        collaborateurs_par_identifiant = {}
        for nature, element in an.iter_acteurs_et_organes():
            if nature == "organe":
                commission = commission_depuis_organe(element)
                if commission:
                    commissions[commission[0]] = commission[1]
                groupe = groupe_depuis_organe(element)
                if groupe:
                    groupes[groupe[0]] = groupe[1]
                continue
            resultat = elu_depuis_acteur(element)
            if resultat is None:
                ignores += 1
                continue
            identifiant_source, defaults = resultat
            identifiants_actifs.add(identifiant_source)
            membres_par_identifiant[identifiant_source] = commissions_depuis_acteur(element)
            groupes_par_identifiant[identifiant_source] = groupes_depuis_acteur(element)
            collaborateurs_par_identifiant[identifiant_source] = collaborateurs_depuis_acteur(element)
            _, cree = Elu.objects.update_or_create(
                identifiant_source=identifiant_source, defaults=defaults
            )
            crees += cree
            mis_a_jour += not cree
    except requests.RequestException as exc:
        logger.warning(
            "importer_elus_depuis_source: erreur réseau, nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)
    clos = _clore_mandats_absents("AN", identifiants_actifs)
    membres = _remplacer_commissions("AN", commissions, membres_par_identifiant)
    membres_groupes, collaborateurs = _remplacer_groupes_et_collaborateurs(
        groupes, groupes_par_identifiant, collaborateurs_par_identifiant
    )

    logger.info(
        "importer_elus_depuis_source: %s créés, %s mis à jour, %s ignorés (sans mandat actif), "
        "%s mandats clos, %s membres de commission, %s membres de groupe, %s collaborateurs",
        crees,
        mis_a_jour,
        ignores,
        clos,
        membres,
        membres_groupes,
        collaborateurs,
    )
    return {
        "status": "ok",
        "crees": crees,
        "mis_a_jour": mis_a_jour,
        "ignores": ignores,
        "clos": clos,
        "membres_commission": membres,
        "membres_groupe": membres_groupes,
        "collaborateurs": collaborateurs,
    }


def elu_depuis_acteur_legislature(acteur, legislature):
    """
    Comme elu_depuis_acteur, pour le mandat de la `legislature` demandée dans
    l'archive historique ; None si l'acteur n'y a pas siégé (l'archive
    contient aussi sénateurs et ministres). Toujours hors mandat : seule
    l'importation des législatures closes l'appelle. Fonction pure.
    """
    mandat_assemblee = _mandat_assemblee_legislature(acteur, legislature)
    if mandat_assemblee is None:
        return None
    ident = acteur["etatCivil"]["ident"]
    identifiant_source = an.texte(acteur["uid"])
    departement_nom, numero_circonscription = _departement_nom_et_numero(mandat_assemblee)
    defaults = {
        "nom": ident["nom"],
        "prenom": ident["prenom"],
        "chambre": "AN",
        "circonscription": _circonscription(mandat_assemblee),
        "departement_nom": departement_nom,
        "numero_circonscription": numero_circonscription,
        "date_debut_mandat": mandat_assemblee.get("dateDebut"),
        "date_fin_mandat": mandat_assemblee.get("dateFin"),
        "mandat_en_cours": False,
    }
    return identifiant_source, defaults


@shared_task(bind=True, max_retries=3, default_retry_delay=300, **DUREE_IMPORT_HISTORIQUE)
def importer_elus_legislatures_anterieures(self):
    """
    Importe les députés des législatures closes, pour y rattacher leurs
    scrutins, votes et rôles.

    Ne met jamais à jour un élu déjà en base (`get_or_create`) : un député
    réélu garde le même identifiant, et ses données actuelles ne doivent pas
    être écrasées par un import historique. L'archive est parcourue une fois
    pour toutes les législatures.

    Déclenchement : manuel uniquement (législatures closes), avant l'import
    de leurs partis.

    Effets de bord : télécharge l'archive historique des acteurs ; crée les
    Elu manquants. Aucune suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        crees = deja_presents = ignores = 0
        for acteur in an.iter_acteurs_toutes_legislatures():
            resultat = None
            for legislature in an.LEGISLATURES_ANTERIEURES:
                resultat = elu_depuis_acteur_legislature(acteur, legislature)
                if resultat is not None:
                    break
            if resultat is None:
                ignores += 1
                continue
            identifiant_source, defaults = resultat
            _, cree = Elu.objects.get_or_create(
                identifiant_source=identifiant_source, defaults=defaults
            )
            crees += cree
            deja_presents += not cree
    except requests.RequestException as exc:
        logger.warning(
            "importer_elus_legislatures_anterieures: erreur réseau, nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)

    logger.info(
        "importer_elus_legislatures_anterieures: %s créés, %s déjà présents (non modifiés), "
        "%s ignorés (pas de mandat pour ces législatures)",
        crees,
        deja_presents,
        ignores,
    )
    return {"status": "ok", "crees": crees, "deja_presents": deja_presents, "ignores": ignores}


def elu_depuis_senateur(general_row, mandat, mandat_en_cours):
    """
    `(identifiant_source, defaults)` d'un sénateur, d'après sa ligne de
    ODSEN_GENERAL et son mandat le plus récent (`mandat`, éventuellement
    None : les dates restent alors vides plutôt que de faire échouer
    l'import). `mandat_en_cours` est donné par l'appelant, qui le sait, et
    jamais déduit d'une date qui peut manquer. Fonction pure.
    """
    identifiant_source = general_row["Matricule"]
    departement_nom = general_row.get("Circonscription") or ""
    defaults = {
        "nom": general_row["Nom_usuel"],
        "prenom": general_row["Prenom_usuel"],
        "chambre": "SENAT",
        "circonscription": departement_nom,
        # Le département, normalisé : clé de rapprochement avec les contours.
        "departement_nom": normaliser_departement(departement_nom),
        "date_debut_mandat": mandat["date_debut"] if mandat else None,
        "date_fin_mandat": mandat["date_fin"] if mandat else None,
        "mandat_en_cours": mandat_en_cours,
    }
    # Le dump de repli (sn.senateur_depuis_ligne_sen) n'a pas ces colonnes :
    # absentes, elles ne sont pas écrites, pour ne pas effacer ce
    # qu'ODSEN_GENERAL avait donné la veille.
    if "Date_naissance" in general_row:
        defaults["date_naissance"] = sn.date_depuis_export(general_row["Date_naissance"])
    if "Description_de_la_profession" in general_row:
        defaults["profession"] = (general_row["Description_de_la_profession"] or "").strip()
    if "Courrier_electronique" in general_row:
        email = (general_row["Courrier_electronique"] or "").strip()
        defaults["email"] = email if "@" in email else ""
    return identifiant_source, defaults


def commission_depuis_senateur(general_row):
    """
    `(identifiant_source, defaults)` de la commission permanente d'un
    sénateur, ou None. ODSEN_GENERAL n'en donne que le libellé (« commission
    de la culture »), qui sert donc aussi de clé. Fonction pure.
    """
    libelle = (general_row.get("Commission_permanente") or "").strip()
    if not libelle:
        return None
    libelle = libelle[0].upper() + libelle[1:]
    return f"SENAT:{slugify(libelle)}", {"chambre": "SENAT", "libelle": libelle, "libelle_abrege": ""}


def mandat_le_plus_recent_par_matricule(mandats):
    """
    Le mandat sénatorial le plus récent de chaque matricule. Sert aussi à
    l'import des votes, qui crée à la volée les anciens sénateurs. Fonction
    pure.
    """
    resultat = {}
    for mandat in mandats:
        if mandat["date_debut"] is None:
            continue
        mandat_retenu = resultat.get(mandat["matricule"])
        if mandat_retenu is None or mandat["date_debut"] > mandat_retenu["date_debut"]:
            resultat[mandat["matricule"]] = mandat
    return resultat


def mandat_sans_dump(mandat_en_base, debut_nouveaux_mandats):
    """
    Mandat d'un sénateur actif quand le dump est vide (sn.DumpSenatVide) :
    un mandat déjà en cours garde ses dates ; sinon, le sénateur entre en
    fonction au début des mandats du renouvellement. Approximation : un réélu
    garde la date de son mandat précédent jusqu'au retour du dump. Fonction
    pure.
    """
    if mandat_en_base and mandat_en_base["en_cours"]:
        return {"date_debut": mandat_en_base["date_debut"], "date_fin": mandat_en_base["date_fin"]}
    return {"date_debut": debut_nouveaux_mandats, "date_fin": None}


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_elus_depuis_senat(self):
    """
    Importe les sénateurs en fonction (« ACTIF » dans ODSEN_GENERAL), les
    deux moitiés de l'hémicycle, qui votent ensemble, et clôt les sortants.

    Si le dump des mandats est vide (sn.DumpSenatVide), la liste des
    sénateurs est quand même mise à jour, avec des dates approchées
    (mandat_sans_dump), puis la tâche échoue exprès : l'échec reste visible
    tant que la source est incomplète.

    Déclenchement : Celery Beat, chaque nuit, avant l'import des partis du
    Sénat ; ou manuel.

    Effets de bord : télécharge ODSEN_GENERAL et le dump des mandats ; upsert
    d'Elu sur le matricule (avec naissance, profession, mail quand
    ODSEN_GENERAL les donne) ; repasse en mandat un ancien redevenu actif,
    clôt les absents. Commissions : upsert, et remplacement des appartenances
    des sénateurs (état courant), sauf sur le dump de repli qui ne les donne
    pas. Aucun élu supprimé.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement ;
    pas pour DumpSenatVide, republié au mieux la nuit suivante.
    """
    try:
        try:
            mandats_par_matricule = mandat_le_plus_recent_par_matricule(
                sn.iter_mandats_senatoriaux()
            )
            dump_vide = None
        except sn.DumpSenatVide as exc:
            dump_vide = exc
            mandats_en_base = {
                identifiant: {"en_cours": en_cours, "date_debut": debut, "date_fin": fin}
                for identifiant, en_cours, debut, fin in Elu.objects.filter(
                    chambre="SENAT"
                ).values_list(
                    "identifiant_source", "mandat_en_cours", "date_debut_mandat", "date_fin_mandat"
                )
            }

        crees = mis_a_jour = ignores = 0
        identifiants_actifs = set()
        commissions = {}
        membres_par_identifiant = {}
        # Faux avec le dump de repli, sans colonne de commission : les
        # appartenances en base sont alors gardées telles quelles.
        commissions_publiees = False
        for general_row in sn.iter_senateurs():
            if general_row.get("Etat") != "ACTIF":
                ignores += 1
                continue
            commissions_publiees = commissions_publiees or "Commission_permanente" in general_row
            commission = commission_depuis_senateur(general_row)
            if commission:
                commissions[commission[0]] = commission[1]
                membres_par_identifiant[general_row["Matricule"]] = [(commission[0], "", None)]
            if dump_vide:
                mandat = mandat_sans_dump(
                    mandats_en_base.get(general_row["Matricule"]),
                    sn.DEBUT_MANDATS_TRIENNAT_COURANT,
                )
            else:
                mandat = mandats_par_matricule.get(general_row["Matricule"])
            identifiant_source, defaults = elu_depuis_senateur(
                general_row, mandat, mandat_en_cours=True
            )
            identifiants_actifs.add(identifiant_source)
            _, cree = Elu.objects.update_or_create(
                identifiant_source=identifiant_source, defaults=defaults
            )
            crees += cree
            mis_a_jour += not cree
    except requests.RequestException as exc:
        logger.warning(
            "importer_elus_depuis_senat: erreur réseau, nouvelle tentative programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)
    clos = _clore_mandats_absents("SENAT", identifiants_actifs)
    if commissions_publiees:
        _remplacer_commissions("SENAT", commissions, membres_par_identifiant)

    logger.info(
        "importer_elus_depuis_senat: %s créés, %s mis à jour, %s ignorés (non actifs), "
        "%s mandats clos",
        crees,
        mis_a_jour,
        ignores,
        clos,
    )
    if dump_vide:
        raise sn.DumpSenatVide(
            f"{dump_vide} : sénateurs mis à jour depuis ODSEN_GENERAL sans les dates de "
            f"mandat du dump ({crees} créés, {mis_a_jour} mis à jour, {clos} mandats clos)"
        )
    return {
        "status": "ok",
        "crees": crees,
        "mis_a_jour": mis_a_jour,
        "ignores": ignores,
        "clos": clos,
    }


def _membership_mandat_en_cours(detail, role):
    """
    L'appartenance de `role` encore en cours (sans `endDate`) d'un
    eurodéputé, ou None : un élu peut avoir plusieurs mandats non
    consécutifs. Fonction pure.
    """
    for membership in detail.get("hasMembership", []):
        if membership.get("role") != role:
            continue
        if membership.get("memberDuring", {}).get("endDate") is None:
            return membership
    return None


def elu_depuis_mep(detail):
    """
    `(identifiant_source, defaults)` d'un eurodéputé, identifié « UE<id> »,
    ou None sans mandat en cours. Pas de circonscription : élection sur liste
    nationale. Toujours en mandat : seuls les élus actuels sont importés.
    Fonction pure.
    """
    mandat = _membership_mandat_en_cours(detail, "def/ep-roles/MEMBER_PARLIAMENT")
    if mandat is None:
        return None
    identifiant_source = f"UE{detail['identifier']}"
    defaults = {
        "nom": detail["familyName"],
        "prenom": detail["givenName"],
        "chambre": "UE",
        "circonscription": "",
        "departement_nom": "",
        "numero_circonscription": None,
        "date_debut_mandat": mandat["memberDuring"]["startDate"],
        "date_fin_mandat": None,
        "mandat_en_cours": True,
        "date_naissance": detail.get("bday") or None,
        "lieu_naissance": (detail.get("placeOfBirth") or "").strip(),
        "email": (detail.get("hasEmail") or "").removeprefix("mailto:").strip(),
        "url_photo_source": detail.get("img") or "",
    }
    return identifiant_source, defaults


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_elus_depuis_parlement_europeen(self):
    """
    Importe les eurodéputés français en mandat depuis l'API du Parlement
    européen.

    Déclenchement : Celery Beat, chaque jour, avant l'import des partis PE ;
    ou manuel.

    Effets de bord : la liste des eurodéputés français, puis une requête par
    élu, sous la limite de débit de l'API ; upsert d'Elu, avec naissance,
    mail et adresse de la photo. Un élu sorti reste en base mais n'est plus
    en mandat.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement ;
    une erreur de format remonte aussitôt.
    """
    try:
        crees = mis_a_jour = ignores = 0
        identifiants_actifs = set()
        for resume in pe.iter_meps_actuels_fr():
            detail = pe.mep_detail(resume["identifier"])
            resultat = elu_depuis_mep(detail)
            if resultat is None:
                ignores += 1
                continue
            identifiant_source, defaults = resultat
            identifiants_actifs.add(identifiant_source)
            _, cree = Elu.objects.update_or_create(
                identifiant_source=identifiant_source, defaults=defaults
            )
            crees += cree
            mis_a_jour += not cree
    except requests.RequestException as exc:
        logger.warning(
            "importer_elus_depuis_parlement_europeen: erreur réseau, nouvelle tentative "
            "programmée (%s)",
            exc,
        )
        raise self.retry(exc=exc)
    clos = _clore_mandats_absents("UE", identifiants_actifs)

    logger.info(
        "importer_elus_depuis_parlement_europeen: %s créés, %s mis à jour, %s ignorés "
        "(sans mandat en cours), %s mandats clos",
        crees,
        mis_a_jour,
        ignores,
        clos,
    )
    return {
        "status": "ok",
        "crees": crees,
        "mis_a_jour": mis_a_jour,
        "ignores": ignores,
        "clos": clos,
    }


# Une photo officielle change rarement : une copie plus récente que ce délai
# n'est pas retéléchargée, ce qui limite l'import quotidien aux nouveaux élus
# et à une petite part des autres.
DUREE_VALIDITE_PHOTO = timedelta(days=90)


def photo_a_copier(url_source, copie):
    """
    Vrai si la photo à `url_source` doit être (re)téléchargée : pas encore
    copiée, adresse changée, ou copie plus ancienne que
    DUREE_VALIDITE_PHOTO. `copie` : `(url_source, mise_a_jour)` de la copie
    en base, ou None. Fonction pure.
    """
    if not url_source:
        return False
    if copie is None:
        return True
    url_copiee, mise_a_jour = copie
    return url_copiee != url_source or timezone.now() - mise_a_jour > DUREE_VALIDITE_PHOTO


@shared_task(bind=True, max_retries=3, default_retry_delay=600)
def importer_photos_elus(self):
    """
    Copie en base les photos officielles des élus en mandat (adresse posée
    par les imports AN et Parlement européen ; le Sénat n'en publie pas),
    pour que le site les serve lui-même.

    Déclenchement : Celery Beat, chaque nuit, après les imports d'élus ; ou
    manuel.

    Effets de bord : une requête par photo à copier (voir photo_a_copier),
    vers assemblee-nationale.fr ou europarl.europa.eu ; upsert de PhotoElu ;
    suppression de la copie d'un élu dont la source n'a plus de photo (404)
    ou qui n'a plus d'adresse de photo.

    Retry : 3 tentatives à 10 minutes d'intervalle pour une erreur réseau
    (les photos déjà copiées sont gardées, la reprise ne refait que les
    autres) ; une image invalide (type, taille) est journalisée et sautée,
    sans faire échouer les autres.
    """
    copies = {
        elu_id: (url, mise_a_jour)
        for elu_id, url, mise_a_jour in PhotoElu.objects.values_list(
            "elu_id", "url_source", "mise_a_jour"
        )
    }
    elus = Elu.objects.filter(mandat_en_cours=True).values_list("pk", "url_photo_source")
    copiees = absentes = invalides = 0
    session = requests.Session()
    try:
        for elu_id, url_source in elus:
            if not url_source:
                continue
            if not photo_a_copier(url_source, copies.get(elu_id)):
                continue
            try:
                contenu, type_mime = photos.telecharger_photo(url_source, session=session)
            except photos.PhotoAbsente:
                PhotoElu.objects.filter(elu_id=elu_id).delete()
                absentes += 1
                continue
            except photos.PhotoInvalide as exc:
                logger.warning("importer_photos_elus: photo ignorée (%s)", exc)
                invalides += 1
                continue
            PhotoElu.objects.update_or_create(
                elu_id=elu_id,
                defaults={
                    "contenu": contenu,
                    "type_mime": type_mime,
                    "url_source": url_source,
                    "empreinte": hashlib.sha256(contenu).hexdigest(),
                },
            )
            copiees += 1
    except requests.RequestException as exc:
        logger.warning("importer_photos_elus: erreur réseau, nouvelle tentative (%s)", exc)
        raise self.retry(exc=exc)
    finally:
        session.close()
    sans_adresse, _ = PhotoElu.objects.filter(elu__url_photo_source="").delete()
    logger.info(
        "importer_photos_elus: %s copiées, %s absentes de la source, %s invalides, "
        "%s copies sans adresse supprimées",
        copiees,
        absentes,
        invalides,
        sans_adresse,
    )
    return {
        "status": "ok",
        "copiees": copiees,
        "absentes": absentes,
        "invalides": invalides,
    }


# Matricule sénatorial en fin de chemin senat.fr (« …/abate_patrick14263u »).
_RE_MATRICULE_SENAT = re.compile(r"(\d+[a-z])$")


def identifiant_source_depuis_wikidata(chambre, valeur):
    """
    `Elu.identifiant_source` correspondant à la valeur d'un identifiant
    officiel lu sur Wikidata (voir wikidata.PROPRIETE_PAR_CHAMBRE), ou None
    si elle n'a pas la forme attendue. Fonction pure.
    """
    if chambre == "AN":
        return f"PA{valeur}" if valeur.isdigit() else None
    if chambre == "UE":
        return f"UE{valeur}" if valeur.isdigit() else None
    if chambre == "SENAT":
        correspondance = _RE_MATRICULE_SENAT.search(valeur)
        return correspondance.group(1).upper() if correspondance else None
    return None


@shared_task(bind=True, max_retries=3, default_retry_delay=900)
def importer_liens_wikipedia(self):
    """
    Relie chaque élu (AN, Sénat, Parlement européen, anciens compris) à son
    article de Wikipédia en français, par Wikidata et l'identifiant officiel.

    Déclenchement : Celery Beat, chaque dimanche (un lien change rarement) ;
    ou manuel.

    Effets de bord : une requête SPARQL par chambre vers query.wikidata.org ;
    met à jour `Elu.url_wikipedia` (vidé pour un élu que Wikidata ne relie
    plus). Une chambre dont la réponse est vide n'est pas touchée : une
    panne silencieuse de la source n'efface pas les liens.

    Retry : 3 tentatives à 15 minutes d'intervalle, erreurs réseau et HTTP
    (le point d'accès public est souvent saturé) ; une réponse mal formée
    remonte aussitôt.
    """
    resultat = {"status": "ok"}
    for chambre, propriete in wikidata.PROPRIETE_PAR_CHAMBRE.items():
        try:
            articles = wikidata.articles_wikipedia(propriete)
        except requests.RequestException as exc:
            logger.warning("importer_liens_wikipedia: erreur réseau (%s), nouvelle tentative", exc)
            raise self.retry(exc=exc)
        liens = {}
        for valeur, url in articles.items():
            identifiant = identifiant_source_depuis_wikidata(chambre, valeur)
            if identifiant:
                liens[identifiant] = url
        if not liens:
            logger.warning("importer_liens_wikipedia: aucun lien pour %s, rien n'est modifié", chambre)
            resultat[chambre] = 0
            continue
        modifies = 0
        for elu in Elu.objects.filter(chambre=chambre).only("pk", "identifiant_source", "url_wikipedia"):
            url = liens.get(elu.identifiant_source, "")
            if url != elu.url_wikipedia:
                elu.url_wikipedia = url
                elu.save(update_fields=["url_wikipedia"])
                modifies += 1
        resultat[chambre] = modifies
    logger.info("importer_liens_wikipedia: %s", resultat)
    return resultat
