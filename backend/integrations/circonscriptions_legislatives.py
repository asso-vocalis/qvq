"""
Contours des circonscriptions législatives (data.gouv.fr, d'après le
ministère de l'Intérieur), pour apps.circonscriptions.

Chaque `feature` porte `codeDepartement`, `nomDepartement`,
`codeCirconscription` (département + numéro sur 2 chiffres) et
`nomCirconscription`. Manquent les collectivités du Pacifique et
Saint-Barthélemy/Saint-Martin (lues dans OpenStreetMap, voir
openstreetmap.py) et les Français établis hors de France.
"""

import csv
import io

import requests

# Permalien data.gouv.fr de la version simplifiée « p20 », assez précise
# pour situer un point.
URL_CONTOURS_GEOJSON = (
    "https://www.data.gouv.fr/api/1/datasets/r/67c0f382-dc8d-4d1f-8a76-1162c53b9dfe"
)

TIMEOUT_SECONDES = 60


def iter_circonscriptions():
    """`feature` GeoJSON de chaque circonscription."""
    reponse = requests.get(URL_CONTOURS_GEOJSON, timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    yield from reponse.json()["features"]


# Bureaux de vote et leur circonscription (même producteur), d'après les
# législatives 2022 : seule source exacte des communes réparties sur
# plusieurs circonscriptions, que le recoupement des contours communaux
# simplifiés surestime. `codeDepartement` vaut « ZZ » pour l'étranger.
URL_BUREAUX_DE_VOTE_CSV = (
    "https://www.data.gouv.fr/api/1/datasets/r/ed6c2f24-2b83-4a26-a1a2-14c928b58b0b"
)


def iter_bureaux_de_vote():
    """Un dict par bureau de vote (colonnes du CSV)."""
    reponse = requests.get(URL_BUREAUX_DE_VOTE_CSV, timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    reponse.encoding = "utf-8"
    yield from csv.DictReader(io.StringIO(reponse.text))
