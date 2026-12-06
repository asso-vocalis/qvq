"""
Répertoire national des élus (ministère de l'Intérieur, data.gouv.fr) pour
apps.elus_territoriaux : conseillers municipaux, communautaires,
départementaux et régionaux.

Fichiers écartés :
- maires : déjà dans le fichier des conseillers municipaux (doublon) ;
- conseillers d'arrondissement : hors périmètre pour l'instant ;
- assemblées de Corse, Guyane, Martinique : structure différente ;
- députés, sénateurs, eurodéputés : couverts par apps.elus avec leurs
  sources propres.

CSV séparé par `;`, UTF-8, fins de ligne CRLF, dates ISO.
"""

import csv

import requests

# Permaliens data.gouv.fr : la ressource est republiée chaque trimestre sous
# le même identifiant.
URL_CONSEILLERS_MUNICIPAUX = "https://www.data.gouv.fr/api/1/datasets/r/d5f400de-ae3f-4966-8cb6-a85c70c6c24a"
URL_CONSEILLERS_COMMUNAUTAIRES = "https://www.data.gouv.fr/api/1/datasets/r/41d95d7d-b172-4636-ac44-32656367cdc7"
URL_CONSEILLERS_DEPARTEMENTAUX = "https://www.data.gouv.fr/api/1/datasets/r/601ef073-d986-4582-8e1a-ed14dc857fba"
URL_CONSEILLERS_REGIONAUX = "https://www.data.gouv.fr/api/1/datasets/r/430e13f9-834b-4411-a1a8-da0b4b6e715c"

TIMEOUT_SECONDES = 120


def _iter_lignes_csv(url):
    """
    Un dict par ligne, lu en flux. Suppose qu'aucune valeur ne contient de
    retour à la ligne, ce qui vaut pour ces fichiers (codes et libellés courts).
    """
    reponse = requests.get(url, stream=True, timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    lignes = (ligne.decode("utf-8").rstrip("\r") for ligne in reponse.iter_lines() if ligne)
    yield from csv.DictReader(lignes, delimiter=";")


def iter_conseillers_municipaux():
    """Conseillers municipaux, maires et adjoints compris (« Libellé de la fonction »)."""
    yield from _iter_lignes_csv(URL_CONSEILLERS_MUNICIPAUX)


def iter_conseillers_communautaires():
    """Conseillers communautaires (représentants des communes dans les EPCI)."""
    yield from _iter_lignes_csv(URL_CONSEILLERS_COMMUNAUTAIRES)


def iter_conseillers_departementaux():
    """Un dict par ligne du fichier RNE des conseillers départementaux."""
    yield from _iter_lignes_csv(URL_CONSEILLERS_DEPARTEMENTAUX)


def iter_conseillers_regionaux():
    """Un dict par ligne du fichier RNE des conseillers régionaux."""
    yield from _iter_lignes_csv(URL_CONSEILLERS_REGIONAUX)
