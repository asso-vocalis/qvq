"""
Contours administratifs d'Etalab (ADMIN EXPRESS de l'IGN, en GeoJSON) pour
la carte des territoires (apps.territoires) : régions, départements, EPCI,
communes.

On prend la précision la plus grossière (1 km), la seule assez légère pour
un navigateur, sans perte visible à l'écran.

Chaque `feature` porte `code`, `nom` et, selon le niveau, `region`,
`departement` et `epci` ; la géométrie est un Polygon ou un MultiPolygon.

Le chemin porte le millésime, à mettre à jour une fois par an. Le suffixe
`latest/` est écarté : son contenu changerait sans que le code bouge.
"""

import requests

MILLESIME = "2026"

# Du plus large au plus fin : le sélecteur de niveau de la carte suit cet ordre.
NIVEAUX = ("regions", "departements", "epci", "communes")

PRECISION = "1000m"

_URL = (
    "https://etalab-datasets.geo.data.gouv.fr/contours-administratifs/"
    "{millesime}/geojson/{niveau}-{precision}.geojson"
)

TIMEOUT_SECONDES = 120


def url_contours(niveau, millesime=MILLESIME):
    """URL du fichier GeoJSON des contours d'un `niveau`."""
    return _URL.format(millesime=millesime, niveau=niveau, precision=PRECISION)


def iter_contours(niveau):
    """
    `feature` GeoJSON de chaque territoire du `niveau`, dans l'ordre du
    fichier. Chargé d'un bloc : la lecture n'a lieu qu'à l'import.
    """
    reponse = requests.get(url_contours(niveau), timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    yield from reponse.json()["features"]
