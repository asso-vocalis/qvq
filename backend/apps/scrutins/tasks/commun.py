"""Éléments partagés par les imports de scrutins (journal, erreurs réseau retentées)."""
import logging

import requests
import urllib3.exceptions

logger = logging.getLogger(__name__)

# Une connexion coupée en pleine lecture d'un flux remonte d'urllib3, pas de
# requests : à retenter comme toute erreur réseau.
ERREURS_RESEAU = (requests.RequestException, urllib3.exceptions.HTTPError)
