"""
Wikidata, pour relier un élu à sa page Wikipédia en français. Les sources
parlementaires n'en donnent aucune ; Wikidata porte l'identifiant officiel de
chaque élu (AN, Sénat, Parlement européen) à côté de ses articles, ce qui
évite une recherche par nom, trompée par les homonymes.

Ne connaît que le point d'accès SPARQL et le format de sa réponse ; le
rapprochement avec les élus est fait par la tâche (apps.elus.tasks).
"""
import requests

URL_SPARQL = "https://query.wikidata.org/sparql"

# Propriétés Wikidata des identifiants officiels, par chambre.
#   P4123 : identifiant AN, sans le préfixe de l'uid (« 605782 » pour PA605782)
#   P1808 : chemin de la page senat.fr, terminé par le matricule
#           (« senateur/abate_patrick14263u »)
#   P1186 : identifiant du Parlement européen (« 5565 »)
PROPRIETE_PAR_CHAMBRE = {"AN": "P4123", "SENAT": "P1808", "UE": "P1186"}

# Le point d'accès public coupe les requêtes au-delà d'une minute ; une
# propriété entière se lit en quelques secondes.
TIMEOUT_SECONDES = 90

# Wikimedia demande un User-Agent qui identifie le client.
USER_AGENT = "QuiVoteQuoi/1.0 (site citoyen de transparence, open data)"

_REQUETE = """
SELECT ?id ?article WHERE {{
  ?item wdt:{propriete} ?id .
  ?article schema:about ?item ;
           schema:isPartOf <https://fr.wikipedia.org/> .
}}
"""


def articles_wikipedia(propriete):
    """
    `{valeur de l'identifiant: URL de l'article fr.wikipedia}` pour tous les
    éléments Wikidata qui portent `propriete` et ont un article en français.
    Les erreurs réseau et HTTP remontent (requests.RequestException).
    """
    reponse = requests.get(
        URL_SPARQL,
        params={"query": _REQUETE.format(propriete=propriete)},
        headers={"Accept": "application/sparql-results+json", "User-Agent": USER_AGENT},
        timeout=TIMEOUT_SECONDES,
    )
    reponse.raise_for_status()
    return {
        ligne["id"]["value"]: ligne["article"]["value"]
        for ligne in reponse.json()["results"]["bindings"]
    }
