"""Accord d'un élu avec son groupe (encart « Votes en chiffres » des fiches élus)."""
from django.db import connection

from apps.partis.models import AppartenancePartis
from apps.scrutins.models import Scrutin
from apps.votes.models import Vote

EXPRIMES = (Vote.POSITION_POUR, Vote.POSITION_CONTRE, Vote.POSITION_ABSTENTION)

# Le groupe de chaque élu est celui du jour du scrutin (on peut en changer en
# cours de mandat), comme sur la page d'un scrutin. DISTINCT ON : une seule
# appartenance retenue si deux se chevauchent.
_SQL = f"""
WITH appartenance AS (
    SELECT elu_id, parti_id, date_debut, date_fin FROM {AppartenancePartis._meta.db_table}
),
miens AS (
    SELECT DISTINCT ON (v.scrutin_id) v.scrutin_id, v.position, a.parti_id, s.date_scrutin
    FROM {Vote._meta.db_table} v
    JOIN {Scrutin._meta.db_table} s ON s.id = v.scrutin_id
    JOIN appartenance a ON a.elu_id = v.elu_id
        AND a.date_debut <= s.date_scrutin AND (a.date_fin IS NULL OR a.date_fin >= s.date_scrutin)
    WHERE v.elu_id = %(elu)s AND v.position = ANY(%(exprimes)s)
    ORDER BY v.scrutin_id, a.date_debut DESC
),
groupe AS (
    SELECT m.scrutin_id, v.position, count(*) AS nombre
    FROM miens m
    JOIN {Vote._meta.db_table} v ON v.scrutin_id = m.scrutin_id
        AND v.elu_id <> %(elu)s AND v.position = ANY(%(exprimes)s)
    JOIN appartenance a ON a.elu_id = v.elu_id AND a.parti_id = m.parti_id
        AND a.date_debut <= m.date_scrutin AND (a.date_fin IS NULL OR a.date_fin >= m.date_scrutin)
    GROUP BY m.scrutin_id, v.position
),
majorite AS (
    SELECT scrutin_id, min(position) AS position
    FROM (
        SELECT scrutin_id, position, rank() OVER (PARTITION BY scrutin_id ORDER BY nombre DESC) AS rang
        FROM groupe
    ) classement
    WHERE rang = 1
    GROUP BY scrutin_id
    HAVING count(*) = 1
)
SELECT count(*), count(*) FILTER (WHERE m.position = maj.position)
FROM miens m JOIN majorite maj USING (scrutin_id)
"""


def accord_groupe(elu):
    """
    Part des scrutins où `elu` a voté comme la majorité de son groupe :
    repère qui dit plus que des totaux pour/contre bruts. Ne comptent que
    les votes exprimés (pour, contre, abstention) de l'élu, sur les scrutins
    où les autres membres du groupe ont exprimé une position majoritaire
    (une égalité n'en désigne pas).

    Renvoie (accords, scrutins comparables) ; (0, 0) si aucun.
    """
    with connection.cursor() as curseur:
        curseur.execute(_SQL, {"elu": elu.pk, "exprimes": list(EXPRIMES)})
        comparables, accords = curseur.fetchone()
    return accords, comparables
