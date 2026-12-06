"""
Code officiel géographique (INSEE) : référentiel commune -> canton,
département, région pour apps.elus_territoriaux (CommuneReferentiel).

Pas de permalien stable : chaque millésime a sa propre URL, à mettre à jour
une fois par an (voir docs/architecture.md). CSV séparé par `,`, en UTF-8.
"""

import csv

import requests

# Liste des communes au 1er janvier, à changer à chaque millésime.
URL_COMMUNES = "https://www.insee.fr/fr/statistiques/fichier/8740222/v_commune_2026.csv"

TIMEOUT_SECONDES = 60


def iter_communes():
    """
    Un dict par ligne du fichier des communes, en flux. Colonnes utiles :
    COM (code INSEE), DEP, REG, CAN (canton ou pseudo-canton).
    """
    reponse = requests.get(URL_COMMUNES, stream=True, timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    lignes = (ligne.decode("utf-8") for ligne in reponse.iter_lines() if ligne)
    yield from csv.DictReader(lignes, delimiter=",")
