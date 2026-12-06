"""
Annuaire de l'administration (DILA, service-public.gouv.fr) : coordonnées
des mairies, EPCI, conseils départementaux et régionaux, pour
apps.elus_territoriaux. Les autres guichets (gendarmeries, CAF...) sont
filtrés ici.

Source : un JSON `{"service": [...]}` dans une archive tar.bz2 republiée
chaque jour.
"""

import tarfile

import ijson
import requests

# Republiée sous le même nom à chaque mise à jour.
URL_ARCHIVE = "https://lecomarquage.service-public.gouv.fr/donnees_locales_v4/all_latest.tar.bz2"

# Archive la plus lourde des sources du projet.
TIMEOUT_SECONDES = 240

# Types de guichet (pivot[].type_service_local) qui ont un échelon EluTerritorial.
TYPES_RETENUS = {"mairie", "epci", "cg", "cr"}


def _nom_membre_json(tar):
    """Membre JSON de l'archive : son nom porte un horodatage, d'où la recherche par suffixe."""
    for membre in tar:
        if membre.name.endswith("data.gouv_local.json"):
            return membre
    raise ValueError("annuaire_administration: aucun membre 'data.gouv_local.json' dans l'archive DILA")


def iter_organismes_locaux():
    """
    Organismes locaux retenus (TYPES_RETENUS), lus en flux de bout en bout
    (HTTP, tar.bz2, ijson) : on n'en garde qu'une petite partie.
    """
    reponse = requests.get(URL_ARCHIVE, stream=True, timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    # Sans ce drapeau, raw.read() renvoie le flux encore encodé (Content-Encoding).
    reponse.raw.decode_content = True
    with tarfile.open(fileobj=reponse.raw, mode="r|bz2") as tar:
        membre = _nom_membre_json(tar)
        fichier = tar.extractfile(membre)
        for organisme in ijson.items(fichier, "service.item"):
            pivots = organisme.get("pivot") or []
            type_service = pivots[0].get("type_service_local") if pivots else None
            if type_service in TYPES_RETENUS:
                yield organisme
