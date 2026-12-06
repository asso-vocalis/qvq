import hashlib
import logging
import re
import unicodedata
from datetime import date, timedelta

import requests
from celery import shared_task
from django.db import transaction
from django.db.models import Max
from django.utils.text import slugify

from apps.elus.models import Elu

from integrations import annuaire_administration as annuaire
from integrations import cog_insee as cog
from integrations import repertoire_national_elus as rne

from .models import (
    ECHELON_COMMUNE,
    ECHELON_DEPARTEMENT,
    ECHELON_EPCI,
    ECHELON_REGION,
    CollectiviteTerritoriale,
    CommuneReferentiel,
    EluTerritorial,
)

logger = logging.getLogger(__name__)

# Upsert par lots : ligne par ligne, le fichier des conseillers municipaux
# serait bien trop lent. Même mécanisme pour tous les fichiers.
TAILLE_LOT = 5000

# Champs réécrits sur conflit, pour qu'un rejeu corrige une ligne. Exclus : la
# clé, le slug (une URL publiée ne change pas) et la collectivité, renseignée
# par une autre tâche.
_CHAMPS_A_METTRE_A_JOUR = [
    "echelon",
    "nom",
    "prenom",
    "date_naissance",
    "commune_code",
    "commune_nom",
    "code_collectivite_statut_particulier",
    "libelle_collectivite_statut_particulier",
    "epci_siren",
    "epci_nom",
    "canton_code",
    "canton_nom",
    "departement_code",
    "departement_nom",
    "region_code",
    "region_nom",
    "section_departementale_code",
    "section_departementale_nom",
    "fonction",
    "fonction_executive",
    "date_debut_fonction",
    "date_debut_mandat",
    "derniere_vue_le",
]


def _normalise_texte(valeur):
    """Majuscules, sans accents ni espaces superflus : la casse varie d'un export à l'autre."""
    valeur = (valeur or "").strip().upper()
    valeur = unicodedata.normalize("NFKD", valeur)
    return "".join(caractere for caractere in valeur if not unicodedata.combining(caractere))


# Les lignes d'un même import peuvent dater de plusieurs jours (nouvelles
# tentatives) ; les imports, eux, sont mensuels.
TOLERANCE_DERNIER_IMPORT = timedelta(days=7)


def cle_identite(nom, prenom, date_naissance):
    """
    Clé de rapprochement d'une même personne entre deux sources (nom, prénom,
    date de naissance), ou None s'il en manque un : sans la date, les
    homonymes sont trop nombreux. Tirets, apostrophes et espaces sont
    équivalents. Fonction pure.
    """
    nom, prenom = (
        " ".join(re.findall(r"[A-Z0-9]+", _normalise_texte(valeur))) for valeur in (nom, prenom)
    )
    if not (nom and prenom and date_naissance):
        return None
    return nom, prenom, date_naissance


def parlementaires_par_cle(parlementaires):
    """
    `{clé d'identité: pk}` depuis des tuples `(pk, nom, prénom, date de
    naissance)`. Une clé partagée par deux parlementaires est écartée : le
    mandat local ne saurait être attribué. Fonction pure.
    """
    cles = {}
    for pk, nom, prenom, date_naissance in parlementaires:
        cle = cle_identite(nom, prenom, date_naissance)
        if cle is not None:
            cles.setdefault(cle, []).append(pk)
    return {cle: pks[0] for cle, pks in cles.items() if len(pks) == 1}


def _hash_identifiant(echelon, code_geo, nom, prenom, date_naissance):
    """
    Clé de rapprochement (sha1) d'un élu : échelon, code géographique de son
    mandat et identité. Le RNE ne donne aucun identifiant stable ; deux
    homonymes stricts (mêmes nom, prénom, date de naissance et
    collectivité) seraient fusionnés, cas jugé négligeable.
    """
    cle = "|".join(
        [
            echelon,
            _normalise_texte(code_geo),
            _normalise_texte(nom),
            _normalise_texte(prenom),
            date_naissance.isoformat() if date_naissance else "",
        ]
    )
    return hashlib.sha1(cle.encode("utf-8")).hexdigest()


def _slug(prenom, nom, identifiant_source):
    """Slug suffixé par la clé de l'élu, déjà unique : aucune requête par ligne."""
    return f"{slugify(f'{prenom}-{nom}')}-{identifiant_source[:10]}"


def _parse_date(valeur):
    """Date ISO du RNE, ou None si absente ou invalide, sans jamais faire échouer la ligne."""
    if not valeur:
        return None
    try:
        return date.fromisoformat(valeur.strip())
    except ValueError:
        return None


def elu_territorial_depuis_ligne_commune(ligne):
    """
    `(identifiant_source, defaults)` d'un conseiller municipal (maire et
    adjoints compris, reconnus à leur fonction), ou None sans nom ni prénom,
    qui entrent dans la clé. Fonction pure.
    """
    nom = (ligne.get("Nom de l'élu") or "").strip()
    prenom = (ligne.get("Prénom de l'élu") or "").strip()
    if not nom or not prenom:
        return None

    commune_code = (ligne.get("Code de la commune") or "").strip()
    date_naissance = _parse_date(ligne.get("Date de naissance"))
    fonction = (ligne.get("Libellé de la fonction") or "").strip()

    identifiant_source = _hash_identifiant(ECHELON_COMMUNE, commune_code, nom, prenom, date_naissance)
    defaults = {
        "echelon": ECHELON_COMMUNE,
        "nom": nom,
        "prenom": prenom,
        "date_naissance": date_naissance,
        "commune_code": commune_code,
        "commune_nom": (ligne.get("Libellé de la commune") or "").strip(),
        "code_collectivite_statut_particulier": (
            ligne.get("Code de la collectivité à statut particulier") or ""
        ).strip(),
        "libelle_collectivite_statut_particulier": (
            ligne.get("Libellé de la collectivité à statut particulier") or ""
        ).strip(),
        "departement_code": (ligne.get("Code du département") or "").strip(),
        "departement_nom": (ligne.get("Libellé du département") or "").strip(),
        "fonction": fonction,
        "fonction_executive": bool(fonction),
        "date_debut_fonction": _parse_date(ligne.get("Date de début de la fonction")),
        "date_debut_mandat": _parse_date(ligne.get("Date de début du mandat")),
        "derniere_vue_le": date.today(),
        "slug": _slug(prenom, nom, identifiant_source),
    }
    return identifiant_source, defaults


def elu_territorial_depuis_ligne_epci(ligne):
    """
    `(identifiant_source, defaults)` d'un conseiller communautaire : l'EPCI
    et la commune représentée entrent dans la clé. None sans nom ni prénom.
    Fonction pure.
    """
    nom = (ligne.get("Nom de l'élu") or "").strip()
    prenom = (ligne.get("Prénom de l'élu") or "").strip()
    if not nom or not prenom:
        return None

    epci_siren = (ligne.get("N° SIREN") or "").strip()
    commune_code = (ligne.get("Code de la commune de rattachement") or "").strip()
    date_naissance = _parse_date(ligne.get("Date de naissance"))
    fonction = (ligne.get("Libellé de la fonction") or "").strip()

    identifiant_source = _hash_identifiant(
        ECHELON_EPCI, f"{epci_siren}|{commune_code}", nom, prenom, date_naissance
    )
    defaults = {
        "echelon": ECHELON_EPCI,
        "nom": nom,
        "prenom": prenom,
        "date_naissance": date_naissance,
        "commune_code": commune_code,
        "commune_nom": (ligne.get("Libellé de la commune de rattachement") or "").strip(),
        "epci_siren": epci_siren,
        "epci_nom": (ligne.get("Libellé de l'EPCI") or "").strip(),
        "code_collectivite_statut_particulier": (
            ligne.get("Code de la collectivité à statut particulier") or ""
        ).strip(),
        "libelle_collectivite_statut_particulier": (
            ligne.get("Libellé de la collectivité à statut particulier") or ""
        ).strip(),
        "departement_code": (ligne.get("Code du département") or "").strip(),
        "departement_nom": (ligne.get("Libellé du département") or "").strip(),
        "fonction": fonction,
        "fonction_executive": bool(fonction),
        "date_debut_fonction": _parse_date(ligne.get("Date de début de la fonction")),
        "date_debut_mandat": _parse_date(ligne.get("Date de début du mandat")),
        "derniere_vue_le": date.today(),
        "slug": _slug(prenom, nom, identifiant_source),
    }
    return identifiant_source, defaults


def elu_territorial_depuis_ligne_departemental(ligne):
    """
    `(identifiant_source, defaults)` d'un conseiller départemental, ou None
    sans nom ni prénom. Fonction pure.
    """
    nom = (ligne.get("Nom de l'élu") or "").strip()
    prenom = (ligne.get("Prénom de l'élu") or "").strip()
    if not nom or not prenom:
        return None

    canton_code = (ligne.get("Code du canton") or "").strip()
    date_naissance = _parse_date(ligne.get("Date de naissance"))
    fonction = (ligne.get("Libellé de la fonction") or "").strip()

    identifiant_source = _hash_identifiant(ECHELON_DEPARTEMENT, canton_code, nom, prenom, date_naissance)
    defaults = {
        "echelon": ECHELON_DEPARTEMENT,
        "nom": nom,
        "prenom": prenom,
        "date_naissance": date_naissance,
        "canton_code": canton_code,
        "canton_nom": (ligne.get("Libellé du canton") or "").strip(),
        "departement_code": (ligne.get("Code du département") or "").strip(),
        "departement_nom": (ligne.get("Libellé du département") or "").strip(),
        "fonction": fonction,
        "fonction_executive": bool(fonction),
        "date_debut_fonction": _parse_date(ligne.get("Date de début de la fonction")),
        "date_debut_mandat": _parse_date(ligne.get("Date de début du mandat")),
        "derniere_vue_le": date.today(),
        "slug": _slug(prenom, nom, identifiant_source),
    }
    return identifiant_source, defaults


def elu_territorial_depuis_ligne_regional(ligne):
    """
    `(identifiant_source, defaults)` d'un conseiller régional, ou None sans
    nom ni prénom. Le code de section départementale n'a pas le format des
    codes de département (« 1 » pour l'Ain) : il est stocké à part. Fonction
    pure.
    """
    nom = (ligne.get("Nom de l'élu") or "").strip()
    prenom = (ligne.get("Prénom de l'élu") or "").strip()
    if not nom or not prenom:
        return None

    section_code = (ligne.get("Code de la section départementale") or "").strip()
    date_naissance = _parse_date(ligne.get("Date de naissance"))
    fonction = (ligne.get("Libellé de la fonction") or "").strip()

    identifiant_source = _hash_identifiant(ECHELON_REGION, section_code, nom, prenom, date_naissance)
    defaults = {
        "echelon": ECHELON_REGION,
        "nom": nom,
        "prenom": prenom,
        "date_naissance": date_naissance,
        "region_code": (ligne.get("Code de la région") or "").strip(),
        "region_nom": (ligne.get("Libellé de la région") or "").strip(),
        "section_departementale_code": section_code,
        "section_departementale_nom": (ligne.get("Libellé de la section départementale") or "").strip(),
        "fonction": fonction,
        "fonction_executive": bool(fonction),
        "date_debut_fonction": _parse_date(ligne.get("Date de début de la fonction")),
        "date_debut_mandat": _parse_date(ligne.get("Date de début du mandat")),
        "derniere_vue_le": date.today(),
        "slug": _slug(prenom, nom, identifiant_source),
    }
    return identifiant_source, defaults


def _plus_recente(defaults_existants, defaults_nouveaux):
    """
    Entre deux lignes de même clé, garde la plus récente (fonction, puis
    mandat, puis ordre du fichier) : un élu dont la fonction change peut
    apparaître deux fois dans un même export.
    """
    date_existante = defaults_existants["date_debut_fonction"] or defaults_existants["date_debut_mandat"]
    date_nouvelle = defaults_nouveaux["date_debut_fonction"] or defaults_nouveaux["date_debut_mandat"]
    if date_nouvelle is None:
        return defaults_existants
    if date_existante is None:
        return defaults_nouveaux
    return defaults_nouveaux if date_nouvelle >= date_existante else defaults_existants


def _enregistrer_lot(lot):
    """
    Upsert d'un lot sur `identifiant_source`, champs mutables réécrits.
    `lot` est un dict par clé : PostgreSQL refuse qu'un même INSERT ... ON
    CONFLICT touche deux fois la même ligne.
    """
    objets = [EluTerritorial(identifiant_source=cle, **defaults) for cle, defaults in lot.items()]
    EluTerritorial.objects.bulk_create(
        objets,
        update_conflicts=True,
        unique_fields=["identifiant_source"],
        update_fields=_CHAMPS_A_METTRE_A_JOUR,
        batch_size=TAILLE_LOT,
    )
    return len(objets)


def _importer(nom_tache, iterateur, mapping):
    """
    Importe les lignes mappées par lots, dédoublonnés par clé
    (_plus_recente), sans garder tout le fichier en mémoire.
    """
    upsertes = ignorees = 0
    lot = {}
    for ligne in iterateur():
        resultat = mapping(ligne)
        if resultat is None:
            ignorees += 1
            continue
        identifiant_source, defaults = resultat
        if identifiant_source in lot:
            defaults = _plus_recente(lot[identifiant_source], defaults)
        lot[identifiant_source] = defaults
        if len(lot) >= TAILLE_LOT:
            upsertes += _enregistrer_lot(lot)
            lot = {}
    if lot:
        upsertes += _enregistrer_lot(lot)

    logger.info("%s: %s lignes upsertées, %s ignorées (nom/prénom manquant)", nom_tache, upsertes, ignorees)
    return {"status": "ok", "upsertees": upsertes, "ignorees": ignorees}


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_elus_territoriaux_communes(self):
    """
    Importe les conseillers municipaux, maires et adjoints compris, depuis le
    Répertoire national des élus (RNE).

    Déclenchement : Celery Beat, une fois par mois (le RNE est republié
    chaque trimestre, à date variable) ; ou manuel. Indépendante des autres
    tâches.

    Effets de bord : télécharge en flux le fichier des conseillers
    municipaux ; upsert en masse d'EluTerritorial. Aucune suppression : le
    RNE ne publie pas de fin de mandat (voir EluTerritorial.derniere_vue_le).

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement ;
    une erreur de format remonte aussitôt.
    """
    try:
        return _importer(
            "importer_elus_territoriaux_communes",
            rne.iter_conseillers_municipaux,
            elu_territorial_depuis_ligne_commune,
        )
    except requests.RequestException as exc:
        logger.warning(
            "importer_elus_territoriaux_communes: erreur réseau, nouvelle tentative programmée (%s)", exc
        )
        raise self.retry(exc=exc)


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_elus_territoriaux_epci(self):
    """
    Importe les conseillers communautaires depuis le RNE.

    Déclenchement : Celery Beat, une fois par mois ; ou manuel.

    Effets de bord : télécharge en flux le fichier des conseillers
    communautaires ; upsert en masse d'EluTerritorial. Aucune suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        return _importer(
            "importer_elus_territoriaux_epci",
            rne.iter_conseillers_communautaires,
            elu_territorial_depuis_ligne_epci,
        )
    except requests.RequestException as exc:
        logger.warning("importer_elus_territoriaux_epci: erreur réseau, nouvelle tentative programmée (%s)", exc)
        raise self.retry(exc=exc)


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_elus_territoriaux_departementaux(self):
    """
    Importe les conseillers départementaux depuis le RNE.

    Déclenchement : Celery Beat, une fois par mois ; ou manuel.

    Effets de bord : télécharge en flux le fichier des conseillers
    départementaux ; upsert en masse d'EluTerritorial. Aucune suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        return _importer(
            "importer_elus_territoriaux_departementaux",
            rne.iter_conseillers_departementaux,
            elu_territorial_depuis_ligne_departemental,
        )
    except requests.RequestException as exc:
        logger.warning(
            "importer_elus_territoriaux_departementaux: erreur réseau, nouvelle tentative programmée (%s)", exc
        )
        raise self.retry(exc=exc)


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_elus_territoriaux_regionaux(self):
    """
    Importe les conseillers régionaux depuis le RNE.

    Déclenchement : Celery Beat, une fois par mois ; ou manuel.

    Effets de bord : télécharge en flux le fichier des conseillers
    régionaux ; upsert en masse d'EluTerritorial. Aucune suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement.
    """
    try:
        return _importer(
            "importer_elus_territoriaux_regionaux",
            rne.iter_conseillers_regionaux,
            elu_territorial_depuis_ligne_regional,
        )
    except requests.RequestException as exc:
        logger.warning(
            "importer_elus_territoriaux_regionaux: erreur réseau, nouvelle tentative programmée (%s)", exc
        )
        raise self.retry(exc=exc)


_CHAMPS_COMMUNE_REFERENTIEL_A_METTRE_A_JOUR = ["departement_code", "region_code", "canton_code"]


def commune_referentiel_depuis_ligne_cog(ligne):
    """`(commune_code, defaults)` d'une commune du COG, ou None sans code. Fonction pure."""
    commune_code = (ligne.get("COM") or "").strip()
    if not commune_code:
        return None
    defaults = {
        "departement_code": (ligne.get("DEP") or "").strip(),
        "region_code": (ligne.get("REG") or "").strip(),
        "canton_code": (ligne.get("CAN") or "").strip(),
    }
    return commune_code, defaults


def _enregistrer_lot_communes(lot):
    """Upsert d'un lot de CommuneReferentiel sur `commune_code`."""
    objets = [CommuneReferentiel(commune_code=cle, **defaults) for cle, defaults in lot.items()]
    CommuneReferentiel.objects.bulk_create(
        objets,
        update_conflicts=True,
        unique_fields=["commune_code"],
        update_fields=_CHAMPS_COMMUNE_REFERENTIEL_A_METTRE_A_JOUR,
        batch_size=TAILLE_LOT,
    )
    return len(objets)


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_communes_referentiel_depuis_source(self):
    """
    Importe le référentiel commune → canton, département, région du Code
    officiel géographique (INSEE). Le RNE ne donne que l'inverse : c'est ce
    référentiel qui trouve les conseillers départementaux et régionaux d'un
    point de la carte.

    Déclenchement : Celery Beat, une fois par mois ; ou manuel.

    Effets de bord : télécharge en flux le fichier des communes ; upsert en
    masse de CommuneReferentiel. Aucune suppression : une commune fusionnée
    garde ses dernières données.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement ;
    une erreur de format (millésime du COG périmé) remonte aussitôt.
    """
    try:
        upsertees = ignorees = 0
        lot = {}
        for ligne in cog.iter_communes():
            resultat = commune_referentiel_depuis_ligne_cog(ligne)
            if resultat is None:
                ignorees += 1
                continue
            commune_code, defaults = resultat
            lot[commune_code] = defaults
            if len(lot) >= TAILLE_LOT:
                upsertees += _enregistrer_lot_communes(lot)
                lot = {}
        if lot:
            upsertees += _enregistrer_lot_communes(lot)

        logger.info(
            "importer_communes_referentiel_depuis_source: %s lignes upsertées, %s ignorées",
            upsertees,
            ignorees,
        )
        return {"status": "ok", "upsertees": upsertees, "ignorees": ignorees}
    except requests.RequestException as exc:
        logger.warning(
            "importer_communes_referentiel_depuis_source: erreur réseau, nouvelle tentative programmée (%s)", exc
        )
        raise self.retry(exc=exc)


# Type de guichet de l'annuaire DILA → échelon d'élu territorial.
_ECHELON_PAR_TYPE_DILA = {
    "mairie": ECHELON_COMMUNE,
    "epci": ECHELON_EPCI,
    "cg": ECHELON_DEPARTEMENT,
    "cr": ECHELON_REGION,
}

_CHAMPS_COLLECTIVITE_A_METTRE_A_JOUR = [
    "echelon",
    "nom",
    "code_insee_commune",
    "siren",
    "adresse_ligne",
    "adresse_code_postal",
    "adresse_commune",
    "telephone",
    "email",
    "site_web",
    "derniere_vue_le",
]


def collectivite_territoriale_depuis_service(organisme):
    """
    `(identifiant_dila, defaults)` d'un organisme de l'annuaire DILA, ou
    None sans identifiant ni nom. Ne résout pas la commune siège : voir
    rattacher_elus_territoriaux_a_leur_collectivite. Fonction pure.
    """
    identifiant_dila = (organisme.get("id") or "").strip()
    nom = (organisme.get("nom") or "").strip()
    if not identifiant_dila or not nom:
        return None

    pivots = organisme.get("pivot") or []
    type_dila = pivots[0].get("type_service_local") if pivots else None
    echelon = _ECHELON_PAR_TYPE_DILA.get(type_dila)
    if echelon is None:
        return None

    code_insee_commune = (organisme.get("code_insee_commune") or "").strip()
    if not code_insee_commune and pivots:
        codes = pivots[0].get("code_insee_commune") or []
        code_insee_commune = (codes[0] if codes else "").strip()

    telephones = organisme.get("telephone") or []
    emails = organisme.get("adresse_courriel") or []
    sites = organisme.get("site_internet") or []
    adresses = organisme.get("adresse") or []
    adresse = adresses[0] if adresses else {}

    defaults = {
        "echelon": echelon,
        "nom": nom,
        "code_insee_commune": code_insee_commune,
        "siren": (organisme.get("siren") or "").strip(),
        "adresse_ligne": (adresse.get("numero_voie") or "").strip(),
        "adresse_code_postal": (adresse.get("code_postal") or "").strip(),
        "adresse_commune": (adresse.get("nom_commune") or "").strip(),
        "telephone": (telephones[0].get("valeur") or "").strip() if telephones else "",
        "email": (emails[0] or "").strip() if emails else "",
        "site_web": (sites[0].get("valeur") or "").strip() if sites else "",
        "derniere_vue_le": date.today(),
    }
    return identifiant_dila, defaults


def _enregistrer_lot_collectivites(lot):
    """Upsert d'un lot de CollectiviteTerritoriale sur `identifiant_dila`."""
    objets = [CollectiviteTerritoriale(identifiant_dila=cle, **defaults) for cle, defaults in lot.items()]
    CollectiviteTerritoriale.objects.bulk_create(
        objets,
        update_conflicts=True,
        unique_fields=["identifiant_dila"],
        update_fields=_CHAMPS_COLLECTIVITE_A_METTRE_A_JOUR,
        batch_size=TAILLE_LOT,
    )
    return len(objets)


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def importer_collectivites_territoriales(self):
    """
    Importe les coordonnées des mairies, EPCI, conseils départementaux et
    régionaux depuis l'annuaire de l'administration (DILA), pour le contact
    affiché sur la fiche d'un élu territorial.

    Déclenchement : Celery Beat, une fois par mois (les coordonnées changent
    rarement) ; ou manuel. Indépendante des imports du RNE.

    Effets de bord : télécharge en flux l'archive de la DILA ; upsert en
    masse de CollectiviteTerritoriale. Aucune suppression.

    Retry : 3 tentatives à 5 minutes d'intervalle, erreurs réseau seulement ;
    une erreur de format remonte aussitôt.
    """
    try:
        upsertees = ignorees = 0
        lot = {}
        for organisme in annuaire.iter_organismes_locaux():
            resultat = collectivite_territoriale_depuis_service(organisme)
            if resultat is None:
                ignorees += 1
                continue
            identifiant_dila, defaults = resultat
            lot[identifiant_dila] = defaults
            if len(lot) >= TAILLE_LOT:
                upsertees += _enregistrer_lot_collectivites(lot)
                lot = {}
        if lot:
            upsertees += _enregistrer_lot_collectivites(lot)

        logger.info(
            "importer_collectivites_territoriales: %s lignes upsertées, %s ignorées", upsertees, ignorees
        )
        return {"status": "ok", "upsertees": upsertees, "ignorees": ignorees}
    except requests.RequestException as exc:
        logger.warning(
            "importer_collectivites_territoriales: erreur réseau, nouvelle tentative programmée (%s)", exc
        )
        raise self.retry(exc=exc)


@shared_task
def rattacher_elus_territoriaux_a_leur_collectivite():
    """
    Relie chaque élu territorial à sa collectivité : directement pour les
    communes et EPCI (mêmes codes dans les deux sources), par la commune
    siège pour les départements et régions (via CommuneReferentiel). Sans
    correspondance, rien ne change. Idempotente.

    Déclenchement : Celery Beat, une fois par mois, après les imports du
    RNE, du COG et de la DILA ; ou manuel.

    Effets de bord : uniquement des mises à jour de EluTerritorial.collectivite.

    Retry : aucun, sans appel réseau : une erreur signale une vraie anomalie.
    """
    lies = 0
    for collectivite in CollectiviteTerritoriale.objects.filter(echelon=ECHELON_COMMUNE).exclude(
        code_insee_commune=""
    ):
        lies += EluTerritorial.objects.filter(
            echelon=ECHELON_COMMUNE, commune_code=collectivite.code_insee_commune
        ).update(collectivite=collectivite)

    for collectivite in CollectiviteTerritoriale.objects.filter(echelon=ECHELON_EPCI).exclude(siren=""):
        lies += EluTerritorial.objects.filter(echelon=ECHELON_EPCI, epci_siren=collectivite.siren).update(
            collectivite=collectivite
        )

    # Chargé une fois plutôt qu'une requête par collectivité.
    departement_par_commune = {}
    region_par_commune = {}
    for ref in CommuneReferentiel.objects.all():
        departement_par_commune[ref.commune_code] = ref.departement_code
        region_par_commune[ref.commune_code] = ref.region_code

    for collectivite in CollectiviteTerritoriale.objects.filter(echelon=ECHELON_DEPARTEMENT).exclude(
        code_insee_commune=""
    ):
        departement_code = departement_par_commune.get(collectivite.code_insee_commune)
        if not departement_code:
            continue
        lies += EluTerritorial.objects.filter(
            echelon=ECHELON_DEPARTEMENT, departement_code=departement_code
        ).update(collectivite=collectivite)

    for collectivite in CollectiviteTerritoriale.objects.filter(echelon=ECHELON_REGION).exclude(
        code_insee_commune=""
    ):
        region_code = region_par_commune.get(collectivite.code_insee_commune)
        if not region_code:
            continue
        lies += EluTerritorial.objects.filter(echelon=ECHELON_REGION, region_code=region_code).update(
            collectivite=collectivite
        )

    logger.info("rattacher_elus_territoriaux_a_leur_collectivite: %s lignes rattachées", lies)
    return {"status": "ok", "lies": lies}


@shared_task
def rattacher_elus_territoriaux_aux_parlementaires():
    """
    Relie chaque élu territorial au parlementaire en mandat qui est la même
    personne (cle_identite), pour afficher ses mandats locaux. Seules les
    lignes du dernier import de leur échelon sont reliées : le RNE ne publie
    pas de fin de mandat. Idempotente.

    Déclenchement : Celery Beat, chaque jour, après les imports d'élus ; ou
    manuel.

    Effets de bord : uniquement des mises à jour de EluTerritorial.elu
    (liens posés, changés ou retirés). Aucun appel réseau. Ne change rien
    sans aucun parlementaire rapprochable (base pas encore importée).

    Retry : aucun, sans appel réseau : une erreur signale une vraie anomalie.
    """
    cles = parlementaires_par_cle(
        Elu.objects.filter(mandat_en_cours=True).values_list("pk", "nom", "prenom", "date_naissance")
    )
    if not cles:
        logger.warning("rattacher_elus_territoriaux_aux_parlementaires: aucun parlementaire, rien n'est modifié")
        return {"status": "ok", "lies": 0, "delies": 0}

    dates = {cle[2] for cle in cles}
    lies = {}
    for echelon, dernier in EluTerritorial.objects.order_by().values_list("echelon").annotate(
        dernier=Max("derniere_vue_le")
    ):
        candidats = EluTerritorial.objects.filter(
            echelon=echelon,
            derniere_vue_le__gte=dernier - TOLERANCE_DERNIER_IMPORT,
            date_naissance__in=dates,
        ).values_list("pk", "nom", "prenom", "date_naissance")
        for pk, nom, prenom, date_naissance in candidats.iterator():
            elu = cles.get(cle_identite(nom, prenom, date_naissance))
            if elu is not None:
                lies[pk] = elu

    with transaction.atomic():
        delies = (
            EluTerritorial.objects.filter(elu__isnull=False).exclude(pk__in=lies).update(elu=None)
        )
        EluTerritorial.objects.bulk_update(
            [EluTerritorial(pk=pk, elu_id=elu) for pk, elu in lies.items()], ["elu"], batch_size=500
        )
    logger.info(
        "rattacher_elus_territoriaux_aux_parlementaires: %s mandats locaux rattachés, %s détachés",
        len(lies),
        delies,
    )
    return {"status": "ok", "lies": len(lies), "delies": delies}
