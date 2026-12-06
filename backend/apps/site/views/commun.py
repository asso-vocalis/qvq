"""Éléments partagés par plusieurs modules de vues (journal, ordre d'affichage des fonctions)."""
import logging
import re

logger = logging.getLogger(__name__)


# Rang en tête de fonction (« 1er adjoint », « 10ème Vice-président ») : les
# libellés varient (ème, eme, er), seul le nombre de tête compte.
_RANG_FONCTION_NUMERIQUE = re.compile(r"^(\d+)")


def _rang_fonction(elu):
    """
    Clé de tri d'une liste d'élus territoriaux : l'exécutif (maire,
    président) d'abord, puis les adjoints ou vice-présidents par rang, puis
    les autres membres par nom. L'exécutif se reconnaît à une fonction sans
    rang en tête ; le texte de `fonction` n'est lu que pour trier, jamais
    réécrit à l'affichage.
    """
    fonction = (elu.fonction or "").strip()
    if not fonction:
        return (2, 0, elu.nom)
    correspondance = _RANG_FONCTION_NUMERIQUE.match(fonction)
    if correspondance:
        return (1, int(correspondance.group(1)), "")
    return (0, 0, "")
