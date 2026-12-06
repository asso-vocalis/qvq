"""
Téléchargement des photos officielles des élus (Assemblée nationale,
Parlement européen), pour en garder une copie locale : le site ne fait
jamais charger d'image tierce à ses visiteurs.

Ne connaît que le protocole (HTTP, type et taille de l'image) ; les adresses
viennent des connecteurs de chaque source.
"""
import requests

TIMEOUT_SECONDES = 30

# Une photo officielle pèse quelques dizaines de kilo-octets : au-delà, ce
# n'est plus une photo d'identité, et la base n'a pas à la stocker.
TAILLE_MAX_OCTETS = 2 * 1024 * 1024

TYPES_ACCEPTES = {"image/jpeg", "image/png", "image/webp"}


class PhotoInvalide(Exception):
    """La réponse n'est pas une image exploitable (type ou taille)."""


class PhotoAbsente(Exception):
    """La source n'a pas de photo à cette adresse (404) : rien à copier."""


def telecharger_photo(url, session=None):
    """
    `(contenu, type_mime)` de la photo à `url`. Lève PhotoAbsente sur un 404,
    PhotoInvalide sur un type ou une taille inattendus, et laisse remonter
    les autres erreurs réseau (requests.RequestException), retentées par la
    tâche.
    """
    client = session or requests
    reponse = client.get(url, timeout=TIMEOUT_SECONDES, stream=True)
    try:
        if reponse.status_code == 404:
            raise PhotoAbsente(url)
        reponse.raise_for_status()
        type_mime = reponse.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if type_mime not in TYPES_ACCEPTES:
            raise PhotoInvalide(f"{url} : type {type_mime or 'absent'}")
        contenu = b""
        for morceau in reponse.iter_content(64 * 1024):
            contenu += morceau
            if len(contenu) > TAILLE_MAX_OCTETS:
                raise PhotoInvalide(f"{url} : plus de {TAILLE_MAX_OCTETS} octets")
        if not contenu:
            raise PhotoInvalide(f"{url} : réponse vide")
        return contenu, type_mime
    finally:
        reponse.close()
