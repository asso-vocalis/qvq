"""
Géocodage de la Géoplateforme IGN (data.geopf.fr/geocodage), successeur de
l'API Adresse : résout l'adresse saisie par un visiteur en coordonnées.
Appelé depuis les vues, pas depuis une tâche.
"""

import requests

_BASE_URL = "https://data.geopf.fr/geocodage"

# Court : le visiteur attend la réponse.
TIMEOUT_SECONDES = 10


def rechercher_adresse(q, limit=5):
    """
    `features` GeoJSON correspondant à `q` (adresse même partielle), par
    pertinence : `properties.label`, `citycode` (INSEE), `context`, et
    `geometry.coordinates` en [lon, lat].
    """
    reponse = requests.get(
        f"{_BASE_URL}/search",
        params={"q": q, "limit": limit},
        timeout=TIMEOUT_SECONDES,
    )
    reponse.raise_for_status()
    return reponse.json()["features"]


def inverser(lat, lon):
    """Adresse la plus proche de (lat, lon), ou None (en mer...)."""
    reponse = requests.get(
        f"{_BASE_URL}/reverse",
        params={"lat": lat, "lon": lon, "index": "address"},
        timeout=TIMEOUT_SECONDES,
    )
    reponse.raise_for_status()
    features = reponse.json()["features"]
    return features[0] if features else None


def commune_depuis_point(lat, lon):
    """
    Code INSEE de la commune à (lat, lon). Repli sur le point « commune » le
    plus proche quand aucune adresse n'est voisine (zones rurales, montagne) :
    imprécis près d'une limite communale, mais mieux qu'aucun résultat.
    """
    feature = inverser(lat, lon)
    if feature:
        return feature["properties"]["citycode"]
    reponse = requests.get(
        f"{_BASE_URL}/reverse",
        params={"lat": lat, "lon": lon, "index": "poi", "category": "commune"},
        timeout=TIMEOUT_SECONDES,
    )
    reponse.raise_for_status()
    features = reponse.json()["features"]
    return features[0]["properties"]["citycode"][0] if features else None
