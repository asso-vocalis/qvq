"""
Observatoire législatif du Parlement européen (OEIL), pour apps.scrutins :
synthèses officielles des textes, rédigées par le Parlement et absentes de
l'API open data (integrations.parlement_europeen).

Pas d'API : on lit les pages publiques HTML (fiche de procédure, puis page
de la synthèse).
"""

import re
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from urllib3.util import Retry

URL_BASE = "https://oeil.europarl.europa.eu/oeil/fr"

TIMEOUT_SECONDES = 30

# Début du libellé de l'étape dont on garde la synthèse, à chaque lecture
# (« Texte adopté du Parlement, 1ère lecture/lecture unique ») : celle de ce
# que le Parlement a voté, pas de la proposition ni du rapport de commission.
DEBUT_LIBELLE_TEXTE_ADOPTE = "Texte adopté du Parlement"

_RE_ID_SYNTHESE = re.compile(r"document-summary\?id=(\d+)")


def _session():
    session = requests.Session()
    retry = Retry(total=5, status_forcelist=[429, 500, 502, 503, 504], backoff_factor=1)
    session.mount("https://", requests.adapters.HTTPAdapter(max_retries=retry))
    return session


_SESSION = _session()


def _get_html(chemin, **params):
    reponse = _SESSION.get(f"{URL_BASE}{chemin}", params=params, timeout=TIMEOUT_SECONDES)
    reponse.raise_for_status()
    return reponse.text


def id_synthese_texte_adopte(html_fiche):
    """
    Identifiant de la synthèse du dernier texte adopté par le Parlement sur
    la fiche de procédure `html_fiche`, ou None (pas encore rédigée, ou pas
    de texte adopté). Fonction pure.
    """
    soupe = BeautifulSoup(html_fiche, "html.parser")
    candidats = []
    for ligne in soupe.find_all("tr"):
        entete = ligne.find("th")
        if not entete or not entete.get_text(strip=True).startswith(DEBUT_LIBELLE_TEXTE_ADOPTE):
            continue
        lien = ligne.find("a", href=_RE_ID_SYNTHESE)
        if not lien:
            continue
        date_texte = next(
            (
                datetime.strptime(cellule.get_text(strip=True), "%d/%m/%Y").date()
                for cellule in ligne.find_all("td")
                if re.fullmatch(r"\d{2}/\d{2}/\d{4}", cellule.get_text(strip=True))
            ),
            None,
        )
        candidats.append((date_texte or datetime.min.date(), int(_RE_ID_SYNTHESE.search(lien["href"]).group(1))))
    return max(candidats)[1] if candidats else None


def texte_synthese(html_synthese):
    """
    Texte brut de la page de synthèse `html_synthese`, un paragraphe par
    ligne vide, plutôt que du HTML externe (issu de Word) à afficher. Chaîne
    vide si la page n'a pas le bloc attendu. Fonction pure.
    """
    soupe = BeautifulSoup(html_synthese, "html.parser")
    contenu = soupe.select_one(".es_product-content")
    if contenu is None:
        return ""
    paragraphes = []
    for bloc in contenu.find_all(["p", "li", "h2", "h3", "h4"]):
        # Un paragraphe dans un élément de liste est déjà pris avec lui.
        if bloc.find_parent(["li"]) is not None:
            continue
        texte = " ".join(bloc.get_text(" ").split())
        if texte:
            paragraphes.append(texte)
    return "\n\n".join(paragraphes)


def synthese_texte_adopte(reference_procedure):
    """
    Synthèse du dernier texte adopté de la procédure « 2025/0102(COD) »,
    chaîne vide s'il n'y en a pas encore. Deux requêtes : la fiche, puis la
    synthèse.
    """
    identifiant = id_synthese_texte_adopte(
        _get_html("/procedure-file", reference=reference_procedure)
    )
    if identifiant is None:
        return ""
    return texte_synthese(_get_html("/document-summary", id=identifiant))
