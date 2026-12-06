"""Disposition des sièges d'un hémicycle (diagramme parlementaire), sans dépendance."""
import math

# Part du rayon laissée vide au centre de l'hémicycle.
RAYON_INTERIEUR = 0.4
# Rayon maximal d'un siège : sur un petit scrutin, des points espacés plutôt
# que des disques géants.
RAYON_SIEGE_MAX = 0.035


def disposer_sieges(nombre):
    """
    Positions (x, y) de `nombre` sièges en demi-cercle de rayon 1 centré en
    (0, 0), y vers le bas (repère SVG), et rayon d'un siège. Les sièges sont
    rendus de la gauche vers la droite, par angle : attribués dans cet
    ordre, chaque groupe occupe une part de l'hémicycle, sur tous les rangs.

    Le nombre de rangs est le plus petit qui loge tous les sièges, l'écart
    entre deux rangs servant aussi d'écart minimal entre deux sièges d'un
    rang ; chaque rang reçoit une part proportionnelle à sa longueur.
    """
    if nombre <= 0:
        return [], 0
    rangs = 0
    while True:
        rangs += 1
        ecart = (1 - RAYON_INTERIEUR) / max(rangs - 1, 1)
        rayons = [RAYON_INTERIEUR + ecart * i for i in range(rangs)] if rangs > 1 else [0.7]
        capacites = [int(math.pi * rayon / ecart) + 1 for rayon in rayons]
        if sum(capacites) >= nombre:
            break
    longueur = sum(rayons)
    parts = [min(capacite, int(nombre * rayon / longueur)) for rayon, capacite in zip(rayons, capacites)]
    # Le reste des arrondis va aux rangs extérieurs qui ont encore de la place.
    rang = rangs - 1
    while sum(parts) < nombre:
        if parts[rang] < capacites[rang]:
            parts[rang] += 1
        rang = (rang - 1) % rangs
    sieges = []
    for rayon, part in zip(rayons, parts):
        for j in range(part):
            angle = math.pi * (1 - j / (part - 1)) if part > 1 else math.pi / 2
            sieges.append((angle, rayon))
    sieges.sort(key=lambda siege: (-siege[0], siege[1]))
    positions = [(rayon * math.cos(angle), -rayon * math.sin(angle)) for angle, rayon in sieges]
    return positions, min(ecart * 0.4, RAYON_SIEGE_MAX)
