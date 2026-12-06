"""
Contours des circonscriptions législatives absentes du jeu data.gouv.fr
(Nouvelle-Calédonie, Polynésie française, Wallis-et-Futuna,
Saint-Barthélemy/Saint-Martin), lus dans OpenStreetMap faute d'autre source
publique. Licence ODbL : attribution sur la carte (voir
docs/architecture.md).

Les relations sont figées par identifiant plutôt que cherchées par tags :
elles ne changent qu'à un redécoupage, et Overpass est souvent saturé.
polygons.openstreetmap.fr assemble chaque relation en MultiPolygon.

Particularités des données :

- la 1re circonscription de Polynésie a une géométrie invalide (anneaux
  imbriqués), réparée à l'import ;
- les géométries sont très détaillées, simplifiées à l'import ;
- Saint-Barthélemy et Saint-Martin élisent chacun leur sénateur :
  RELATIONS_TERRITOIRES donne le contour de chaque île.
"""

import requests

# `params=0` : sans le tampon par défaut, qui ferait se chevaucher deux
# circonscriptions voisines.
URL_GEOMETRIE_RELATION = "https://polygons.openstreetmap.fr/get_geojson.py?id={id}&params=0"

TIMEOUT_SECONDES = 120

# Exigé par la politique d'usage d'OpenStreetMap.
USER_AGENT = "qui-vote-quoi (import des contours de circonscriptions)"

# Relation OSM -> propriétés au format du jeu data.gouv.fr, pour réutiliser
# le même mapping. Codes de département de l'AN ; noms alignés sur
# Elu.departement_nom.
RELATIONS_CIRCONSCRIPTIONS = {
    7168818: ("ZN", "Nouvelle-Calédonie", "ZN01"),
    7168819: ("ZN", "Nouvelle-Calédonie", "ZN02"),
    7168772: ("ZP", "Polynésie française", "ZP01"),
    7168773: ("ZP", "Polynésie française", "ZP02"),
    7168774: ("ZP", "Polynésie française", "ZP03"),
    7185082: ("ZW", "Wallis-et-Futuna", "ZW01"),
    7185072: ("ZX", "Saint-Barthélemy et Saint-Martin", "ZX01"),
}

# Circonscriptions à cheval sur plusieurs territoires sénatoriaux :
# {relation OSM: Elu.departement_nom du sénateur}.
RELATIONS_TERRITOIRES = {
    "ZX01": {
        1363079: "Saint-Barthélemy",
        299354: "Saint-Martin",
    },
}


def geometrie_relation(identifiant):
    """Géométrie GeoJSON (dict, MultiPolygon) d'une relation OSM."""
    reponse = requests.get(
        URL_GEOMETRIE_RELATION.format(id=identifiant),
        headers={"User-Agent": USER_AGENT},
        timeout=TIMEOUT_SECONDES,
    )
    reponse.raise_for_status()
    return reponse.json()


def iter_circonscriptions():
    """`feature` de chaque circonscription, au format de circonscriptions_legislatives."""
    for identifiant, (code_departement, nom_departement, code) in (
        RELATIONS_CIRCONSCRIPTIONS.items()
    ):
        yield {
            "type": "Feature",
            "properties": {
                "codeDepartement": code_departement,
                "nomDepartement": nom_departement,
                "codeCirconscription": code,
            },
            "geometry": geometrie_relation(identifiant),
        }


def iter_territoires():
    """(code de circonscription, territoire sénatorial, géométrie) de RELATIONS_TERRITOIRES."""
    for code, territoires in RELATIONS_TERRITOIRES.items():
        for identifiant, nom in territoires.items():
            yield code, nom, geometrie_relation(identifiant)
