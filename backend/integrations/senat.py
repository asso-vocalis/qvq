"""
Open data du Sénat (data.senat.fr, senat.fr), pour les imports de
apps.elus, apps.partis, apps.scrutins et apps.votes.

Deux formats :
- sénateurs et groupes : exports JSON de data.senat.fr, et le dump
  PostgreSQL de la même base pour les mandats (et en repli) ;
- scrutins : seuls les votes nominatifs sont en JSON ; titre, date,
  résultat et dossier se lisent dans les pages HTML publiques, sans contrat
  de format ;
- parcours des textes : dump PostgreSQL de la base « dosleg » (dossiers
  législatifs).
"""

import io
import logging
import re
import zipfile
from datetime import date

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

_BASE_DATA_URL = "https://data.senat.fr/data/senateurs"
_BASE_SENAT_URL = "https://www.senat.fr"

URL_ODSEN_GENERAL = f"{_BASE_DATA_URL}/ODSEN_GENERAL.json"
# Dump PostgreSQL de la base « sénateurs ». Source des mandats : l'export
# ODSEN_ELUSEN omet les mandats sans date de fin, donc tous ceux en cours.
URL_EXPORT_SENS = f"{_BASE_DATA_URL}/export_sens.zip"
URL_ODSEN_HISTOGROUPES = f"{_BASE_DATA_URL}/ODSEN_HISTOGROUPES.json"
# Dump PostgreSQL de la base des dossiers législatifs, régénéré chaque nuit.
URL_DOSLEG = "https://data.senat.fr/data/dosleg/dosleg.zip"

# « Groupe » des sénateurs sans groupe, où tous les élus d'un renouvellement
# attendent la publication des listes : jamais placé sur l'axe gauche-droite.
CODE_GROUPE_AUCUN = "AUCUN"

# Calendrier de reconstitution des instances après un renouvellement (URL
# sans millésime).
URL_CALENDRIER_RENOUVELLEMENT = (
    f"{_BASE_SENAT_URL}/travaux-parlementaires/seance-publique/ordre-du-jour/"
    "calendrier-de-renouvellement-des-instances-du-senat.html"
)

# Sessions rejouées chaque jour (« 2023 » = 2023-2024). Chaque exécution
# refait une requête par scrutin, d'où une liste limitée aux sessions
# récentes. La dernière peut ne pas encore avoir de page (404 toléré, voir
# iter_scrutins_session).
SESSIONS = ["2020", "2021", "2022", "2023", "2024", "2025", "2026"]

# Sessions closes, importées par les tâches manuelles seulement. Le site
# n'a pas de page de scrutins avant 2006.
SESSIONS_ANTERIEURES = [
    "2006",
    "2007",
    "2008",
    "2009",
    "2010",
    "2011",
    "2012",
    "2013",
    "2014",
    "2015",
    "2016",
    "2017",
    "2018",
    "2019",
]

# Jour du dernier renouvellement : début du « triennat en cours » de la
# fiche élu. À changer à chaque renouvellement.
DEBUT_TRIENNAT_COURANT = date(2026, 9, 27)

# Début des mandats de ce renouvellement (premier jour ouvrable d'octobre),
# pour dater un mandat quand le dump est vide. À changer avec le précédent.
DEBUT_MANDATS_TRIENNAT_COURANT = date(2026, 10, 1)

TIMEOUT_SECONDES = 60

_MOIS_FRANCAIS = {
    "janvier": 1,
    "février": 2,
    "mars": 3,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "août": 8,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "décembre": 12,
}

# « séance du 30 novembre 2024 » dans le titre de la page détail : seule
# source de la date du scrutin.
_RE_DATE_SEANCE = re.compile(
    r"séance du\s+(\d{1,2})\s+([a-zéû]+)\s+(\d{4})", re.IGNORECASE
)

# Numéro lu dans le href, le texte du lien n'étant pas fiable.
_RE_LIEN_SCRUTIN = re.compile(r"scr\d{4}-(\d+)\.html$")


def date_depuis_export(valeur):
    """Date d'un export ODSEN (« AAAA/MM/JJ HH:MM:SS »), ou None."""
    if not valeur:
        return None
    return date.fromisoformat(valeur[:10].replace("/", "-"))


def _get_json(url):
    reponse = requests.get(url, timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    return reponse.json()


def _get_soup(url):
    reponse = requests.get(url, timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    return BeautifulSoup(reponse.content, "html.parser")


def _json_ou_dump(url, depuis_dump):
    """
    Lignes `results` de l'export JSON `url` ; si la réponse n'est pas du JSON
    (page de connexion servie à la place), les mêmes lignes reconstruites
    depuis le dump par `depuis_dump`.

    Une erreur HTTP ou réseau remonte telle quelle, pour être retentée. Si le
    dump est vide aussi, l'erreur du JSON remonte.
    """
    try:
        lignes = _get_json(url)["results"]
    except ValueError as erreur_json:
        # JSONDecodeError hérite de ValueError, contrairement aux erreurs
        # réseau ou HTTP.
        logger.warning("%s ne renvoie pas de JSON, repli sur le dump export_sens", url)
        try:
            return list(depuis_dump(_contenu_dump()))
        except DumpSenatVide:
            raise erreur_json from None
    return lignes


def senateur_depuis_ligne_sen(ligne):
    """Ligne de la table `sen` du dump, au format ODSEN_GENERAL (clés utilisées)."""
    return {
        "Matricule": ligne["senmat"],
        "Nom_usuel": ligne["sennomuse"],
        "Prenom_usuel": ligne["senprenomuse"],
        "Etat": ligne["etasencod"],
        "Circonscription": ligne["sencircou"],
    }


def senateurs_depuis_dump(contenu):
    """Sénateurs (table `sen`) du dump `contenu`, au format ODSEN_GENERAL."""
    for ligne in _table_dump(_lignes_dump(contenu), "sen"):
        yield senateur_depuis_ligne_sen(ligne)


def iter_senateurs():
    """Sénateurs actuels et anciens (ODSEN_GENERAL, ou le dump en repli)."""
    yield from _json_ou_dump(URL_ODSEN_GENERAL, senateurs_depuis_dump)


def iter_table_dump(lignes, table):
    """
    Lignes du bloc `COPY <table> (...) FROM stdin;` d'un dump au format
    texte, en dicts {colonne: valeur} (`\\N` -> None). Les échappements COPY
    ne sont pas décodés, inutiles pour les colonnes lues.

    ValueError si la table manque : un changement de schéma doit faire
    échouer l'import, pas le vider.
    """
    prefixe = f"COPY {table} ("
    lignes = iter(lignes)
    for ligne in lignes:
        if ligne.startswith(prefixe):
            colonnes = ligne[len(prefixe):ligne.index(")")].split(", ")
            break
    else:
        raise ValueError(f"table {table!r} absente du dump")
    for ligne in lignes:
        if ligne == "\\.":
            return
        valeurs = ligne.split("\t")
        yield {
            colonne: None if valeur == "\\N" else valeur
            for colonne, valeur in zip(colonnes, valeurs)
        }


class DumpSenatVide(Exception):
    """
    Dump publié sans aucune table, comme aux lendemains d'un renouvellement.
    Contrairement à une table absente (changement de schéma), la source est
    momentanément incomplète : les tâches peuvent travailler en mode dégradé.
    """


def _date_depuis_dump(valeur):
    """Timestamp du dump ("AAAA-MM-JJ HH:MM:SS") -> `datetime.date`, ou None."""
    return date.fromisoformat(valeur[:10]) if valeur else None


def mandat_depuis_ligne_elusen(ligne):
    """Ligne de `elusen` -> {matricule, date_debut, date_fin} (date_fin None : en cours)."""
    return {
        "matricule": ligne["senmat"],
        "date_debut": _date_depuis_dump(ligne["eludatdeb"]),
        "date_fin": _date_depuis_dump(ligne["eludatfin"]),
    }


def _table_dump(lignes, table):
    """iter_table_dump, avec DumpSenatVide pour un dump sans aucune table."""
    contient_une_table = False

    def lignes_suivies():
        nonlocal contient_une_table
        for ligne in lignes:
            if ligne.startswith("COPY "):
                contient_une_table = True
            yield ligne

    try:
        yield from iter_table_dump(lignes_suivies(), table)
    except ValueError:
        if not contient_une_table:
            raise DumpSenatVide("dump export_sens vide (aucune table)") from None
        raise


def mandats_depuis_lignes_dump(lignes):
    """Mandats de la table `elusen` des `lignes` d'un dump."""
    for ligne in _table_dump(lignes, "elusen"):
        yield mandat_depuis_ligne_elusen(ligne)


def _contenu_dump():
    """Le ZIP export_sens téléchargé (quelques Mo), en octets."""
    reponse = requests.get(URL_EXPORT_SENS, timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    return reponse.content


def _lignes_dump(contenu):
    """Lignes du .sql du ZIP `contenu`, lues au fil de l'eau (relisible)."""
    with zipfile.ZipFile(io.BytesIO(contenu)) as archive:
        nom_sql = next(nom for nom in archive.namelist() if nom.endswith(".sql"))
        with archive.open(nom_sql) as fichier:
            for ligne in io.TextIOWrapper(fichier, encoding="utf-8"):
                yield ligne.rstrip("\n")


def iter_mandats_senatoriaux():
    """Mandats sénatoriaux du dump, plusieurs par sénateur réélu."""
    yield from mandats_depuis_lignes_dump(_lignes_dump(_contenu_dump()))


def appartenance_depuis_ligne_memgrppol(ligne, noms_groupes):
    """
    Ligne de `memgrppol` au format ODSEN_HISTOGROUPES (clés utilisées). Le nom
    court du groupe vient de `grppol.grppollibcou`, via `noms_groupes`.
    """
    code = ligne["grppolcod"]
    return {
        "Matricule": ligne["senmat"],
        "Code_du_groupe_politique": code,
        "Nom_court_du_groupe_politique": noms_groupes.get(code),
        "Date_de_debut_d_appartenance": ligne["memgrppoldatdeb"],
        "Date_de_fin_d_appartenance": ligne["memgrppoldatfin"],
    }


def appartenances_depuis_dump(contenu):
    """
    Appartenances aux groupes du dump, au format ODSEN_HISTOGROUPES. Une
    lecture par table, sans dépendre de leur ordre dans le fichier.
    """
    noms_groupes = {
        ligne["grppolcod"]: ligne["grppollibcou"]
        for ligne in _table_dump(_lignes_dump(contenu), "grppol")
    }
    for ligne in _table_dump(_lignes_dump(contenu), "memgrppol"):
        yield appartenance_depuis_ligne_memgrppol(ligne, noms_groupes)


def iter_appartenances_groupes():
    """Périodes d'appartenance aux groupes (ODSEN_HISTOGROUPES, ou le dump en repli)."""
    yield from _json_ou_dump(URL_ODSEN_HISTOGROUPES, appartenances_depuis_dump)


def iter_scrutins_session(session):
    """
    `{"numero", "dossier_slug"}` de chaque scrutin de la `session`, lus dans
    sa page liste. `dossier_slug` (souvent présent) rattache le scrutin à sa Loi.

    Un 404 n'est toléré que pour la dernière session de SESSIONS, dont la page
    n'existe pas avant le premier scrutin.
    """
    url = f"{_BASE_SENAT_URL}/scrutin-public/scr{session}.html"
    if session == SESSIONS[-1]:
        reponse = requests.get(url, timeout=TIMEOUT_SECONDES)
        if reponse.status_code == 404:
            return
        reponse.raise_for_status()
        soup = BeautifulSoup(reponse.content, "html.parser")
    else:
        soup = _get_soup(url)
    for paragraphe in soup.find_all("p", class_="my-2"):
        lien_scrutin = None
        dossier_slug = None
        for lien in paragraphe.find_all("a", href=True):
            if lien_scrutin is None:
                correspondance = _RE_LIEN_SCRUTIN.search(lien["href"])
                if correspondance:
                    lien_scrutin = correspondance
            if lien["href"].startswith("/dossier-legislatif/"):
                dossier_slug = lien["href"].rsplit("/", 1)[-1].removesuffix(".html")
        if lien_scrutin is None:
            continue
        yield {"numero": lien_scrutin.group(1), "dossier_slug": dossier_slug}


def _date_depuis_titre_seance(titre):
    correspondance = _RE_DATE_SEANCE.search(titre)
    if not correspondance:
        return None
    jour, mois_texte, annee = correspondance.groups()
    mois = _MOIS_FRANCAIS.get(mois_texte.lower())
    if mois is None:
        return None
    return date(int(annee), mois, int(jour))


def scrutin_detail(session, numero):
    """
    `{"date", "objet", "resultat_libelle"}` lus dans la page détail.
    `resultat_libelle` (« adopte », « rejete » ou "") vient de la classe CSS
    du badge, plus stable que son texte.
    """
    soup = _get_soup(
        f"{_BASE_SENAT_URL}/scrutin-public/{session}/scr{session}-{numero}.html"
    )
    titre_seance = soup.find("h1", class_="page-title")
    titre_seance = titre_seance.get_text(strip=True) if titre_seance else ""
    objet = soup.find("p", class_="page-lead")
    objet = objet.get_text(strip=True) if objet else ""

    resultat_libelle = ""
    badge = soup.find("span", class_="text-bg-success")
    if badge is not None:
        resultat_libelle = "adopte"
    else:
        badge = soup.find("span", class_="text-bg-danger")
        if badge is not None:
            resultat_libelle = "rejete"

    return {
        "date": _date_depuis_titre_seance(titre_seance),
        "objet": objet,
        "resultat_libelle": resultat_libelle,
    }


def scrutin_votes(session, numero):
    """
    Votes nominatifs `{"matricule", "vote", "siege"}` (`vote` : p, c, a, n)
    de l'export JSON du scrutin. None sur un 404 : un scrutin sans vote
    nominatif (à main levée...) n'a pas d'export, ce n'est pas une erreur.
    """
    reponse = requests.get(
        f"{_BASE_SENAT_URL}/scrutin-public/{session}/scr{session}-{numero}.json",
        timeout=TIMEOUT_SECONDES,
    )
    if reponse.status_code == 404:
        return None
    reponse.raise_for_status()
    return reponse.json()["votes"]


def dossier_legislatif(slug):
    """`{"titre"}` du dossier : le titre long (page-lead) de préférence au <h1>."""
    soup = _get_soup(f"{_BASE_SENAT_URL}/dossier-legislatif/{slug}.html")
    lead = soup.find("p", class_="page-lead")
    if lead is not None and lead.get_text(strip=True):
        titre = lead.get_text(strip=True)
    else:
        h1 = soup.find("h1", class_="page-title")
        titre = h1.get_text(strip=True) if h1 else slug
    return {"titre": titre}


# Sur la page d'un dossier, les dépôts et rapports du Sénat portent un
# numéro suffixé « (session) », contrairement à ceux de l'AN. « Avis » :
# rapporteur pour avis.
_RE_AUTEUR_SENAT = re.compile(
    r"Texte n°\s*\d+\s*\(\d{4}-\d{4}\)\s*de\s+(.+?),\s*déposé au Sénat",
    re.IGNORECASE,
)
_RE_RAPPORTEUR_SENAT = re.compile(
    r"(Rapport|Avis) n°\s*\d+\s*\(\d{4}-\d{4}\)\s*de\s+(.+?),\s*(?:fait au nom|déposé|saisie)",
    re.IGNORECASE,
)

# Un marqueur pluriel vaut pour plusieurs noms (« MM. X, Y »).
_CIVILITES = ("MM.", "Mmes", "Mme", "M.")


def _prenom_nom_depuis_segment(segment):
    """
    (prénom, nom) d'un segment « Prénom NOM », le nom étant en majuscules sur
    cette page ; None sans ce motif (qualificatif isolé...).
    """
    mots = segment.split()
    nom_mots = []
    while mots and mots[-1].isupper():
        nom_mots.insert(0, mots.pop())
    if not nom_mots or not mots:
        return None
    return " ".join(mots), " ".join(nom_mots)


def _personnes_depuis_liste(texte):
    """
    (prénom, nom) de chaque personne d'une liste du Sénat (« Mme X, MM. Y, Z
    et plusieurs de leurs collègues ») : découpage par virgule et « et », la
    civilité ne précédant que le premier nom d'un groupe.
    """
    segments = re.split(r",\s*|\s+et\s+", texte)
    personnes = []
    for segment in segments:
        segment = segment.strip()
        for civilite in _CIVILITES:
            if segment.startswith(civilite):
                segment = segment[len(civilite):].strip()
                break
        resultat = _prenom_nom_depuis_segment(segment)
        if resultat:
            personnes.append(resultat)
    return personnes


def roles_depuis_texte(texte):
    """
    Auteurs et rapporteurs sénatoriaux cités dans le texte d'une page de
    dossier : `[{"prenom", "nom", "role"}]`. `nom` est en majuscules et sans
    particule, comme dans la source. Peut contenir des doublons.

    Un rapport de CMP qui mêle sénateurs et députés est ignoré en entier :
    les distinguer coûterait un analyseur dédié, pour un risque d'attribuer
    un rôle au mauvais élu.
    """
    roles = []
    for liste_noms in _RE_AUTEUR_SENAT.findall(texte):
        for prenom, nom in _personnes_depuis_liste(liste_noms):
            roles.append({"prenom": prenom, "nom": nom, "role": "auteur"})

    for type_rapport, liste_noms in _RE_RAPPORTEUR_SENAT.findall(texte):
        if "député" in liste_noms.lower():
            continue
        role = "rapporteur" if type_rapport.lower() == "rapport" else "rapporteur pour avis"
        for prenom, nom in _personnes_depuis_liste(liste_noms):
            roles.append({"prenom": prenom, "nom": nom, "role": role})

    return roles


def roles_dossier(slug):
    """Auteurs et rapporteurs du dossier `slug` (voir roles_depuis_texte)."""
    soup = _get_soup(f"{_BASE_SENAT_URL}/dossier-legislatif/{slug}.html")
    texte = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    return roles_depuis_texte(texte)


# Colonnes lues dans le dump dosleg, par table : seules celles du parcours
# d'un texte, pour ne pas garder en mémoire tout le dump.
COLONNES_DOSLEG = {
    "loi": ("loicod", "typloicod", "signet", "loidatjo", "date_decision", "deccoccod"),
    "lecture": ("lecidt", "loicod", "typleccod"),
    "lecass": ("lecassidt", "lecidt", "codass", "ordreass", "orgcod"),
    "texte": ("texcod", "oritxtcod", "lecassidt", "orgcod", "txtoritxtdat"),
    "oritxt": ("oritxtcod", "oritxtlib", "codass"),
    "typlec": ("typleccod", "typleclib", "typlecord"),
    "typloi": ("typloicod", "groupe"),
    "deccoc": ("deccoccod", "deccoclib"),
    "org": ("orgcod", "orgnom"),
}


def tables_dump(lignes, colonnes_par_table):
    """
    `{table: [dict]}` des tables de `colonnes_par_table`, en une seule passe
    sur les `lignes` d'un dump (celui de dosleg est trop gros pour une
    lecture par table). Valeurs débarrassées des espaces de remplissage des
    colonnes `character(n)`, `\\N` -> None.

    DumpSenatVide pour un dump sans aucune table, ValueError si une table
    manque (changement de schéma).
    """
    tables = {table: [] for table in colonnes_par_table}
    contient_une_table = False
    lignes = iter(lignes)
    for ligne in lignes:
        if not ligne.startswith("COPY "):
            continue
        contient_une_table = True
        table = ligne[len("COPY "):ligne.index(" (")]
        if table not in tables:
            continue
        colonnes = ligne[ligne.index("(") + 1:ligne.index(")")].split(", ")
        indices = [colonnes.index(colonne) for colonne in colonnes_par_table[table]]
        for ligne in lignes:
            if ligne == "\\.":
                break
            valeurs = ligne.split("\t")
            tables[table].append(
                {
                    colonne: None if valeurs[indice] == "\\N" else valeurs[indice].strip()
                    for colonne, indice in zip(colonnes_par_table[table], indices)
                }
            )
    if not contient_une_table:
        raise DumpSenatVide("dump dosleg vide (aucune table)")
    manquantes = [table for table, contenu in tables.items() if not contenu]
    if manquantes:
        raise ValueError(f"tables {manquantes!r} absentes du dump dosleg")
    return tables


def dossiers_depuis_tables_dosleg(tables):
    """
    Un dossier par loi des `tables` de dosleg (voir tables_dump) : son
    signet (l'`identifiant_source` d'une Loi du Sénat), son type, sa
    promulgation, la décision du Conseil constitutionnel et ses versions
    datées du texte, chacune avec sa lecture et son passage dans une
    assemblée. Une version sans date est ignorée. Fonction pure.
    """
    oritxt = {ligne["oritxtcod"]: ligne for ligne in tables["oritxt"]}
    typlec = {ligne["typleccod"]: ligne for ligne in tables["typlec"]}
    groupes = {ligne["typloicod"]: ligne["groupe"] or "" for ligne in tables["typloi"]}
    decisions_cc = {ligne["deccoccod"]: ligne["deccoclib"] for ligne in tables["deccoc"]}
    organes = {ligne["orgcod"]: ligne["orgnom"] or "" for ligne in tables["org"]}
    lectures = {ligne["lecidt"]: ligne for ligne in tables["lecture"]}
    passages = {ligne["lecassidt"]: ligne for ligne in tables["lecass"]}

    textes_par_loi = {}
    for texte in tables["texte"]:
        date_texte = _date_depuis_dump(texte["txtoritxtdat"])
        passage = passages.get(texte["lecassidt"])
        lecture = lectures.get(passage["lecidt"]) if passage else None
        if date_texte is None or lecture is None:
            continue
        origine = oritxt.get(texte["oritxtcod"]) or {}
        type_lecture = typlec.get(lecture["typleccod"]) or {}
        textes_par_loi.setdefault(lecture["loicod"], []).append(
            {
                "texcod": texte["texcod"],
                "date": date_texte,
                "origine": texte["oritxtcod"] or "",
                "libelle_origine": origine.get("oritxtlib") or "",
                "assemblee_origine": origine.get("codass") or "",
                "assemblee": passage["codass"] or "",
                "lecture": lecture["typleccod"] or "",
                "libelle_lecture": type_lecture.get("typleclib") or "",
                "ordre_lecture": int(type_lecture.get("typlecord") or 0),
                "ordre_passage": int(passage["ordreass"] or 0),
                "organe": organes.get(texte["orgcod"] or passage["orgcod"] or "", ""),
            }
        )

    for loi in tables["loi"]:
        textes = sorted(
            textes_par_loi.get(loi["loicod"], []),
            key=lambda texte: (
                texte["date"], texte["ordre_lecture"], texte["ordre_passage"], int(texte["texcod"])
            ),
        )
        yield {
            "loicod": loi["loicod"],
            "signet": loi["signet"] or "",
            "groupe": groupes.get(loi["typloicod"], ""),
            "date_promulgation": _date_depuis_dump(loi["loidatjo"]),
            "date_decision_cc": _date_depuis_dump(loi["date_decision"]),
            "decision_cc": decisions_cc.get(loi["deccoccod"] or "", ""),
            "textes": textes,
        }


def iter_dossiers_dosleg():
    """Dossiers législatifs du Sénat (voir dossiers_depuis_tables_dosleg)."""
    reponse = requests.get(URL_DOSLEG, timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    tables = tables_dump(_lignes_dump(reponse.content), COLONNES_DOSLEG)
    yield from dossiers_depuis_tables_dosleg(tables)
