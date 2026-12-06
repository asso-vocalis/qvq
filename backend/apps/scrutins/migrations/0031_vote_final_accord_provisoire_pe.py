from django.db import migrations

# Les scrutins PE déjà en base ne repassent par le titrage qu'avec
# l'enrichissement complet de la mandature (manuel, des heures d'appels à
# l'API) : on réécrit ici leur titre, dont la partie « amendement N (accord
# provisoire) » est exactement celle que `titre_scrutin_pe` produisait pour
# ces votes. Le libellé brut reste dans `description`.
RETITRER = r"""
UPDATE scrutins_scrutin
   SET titre = regexp_replace(
           titre,
           ' — amendement \S+ \(accord provisoire\)',
           ' — vote final sur l''accord provisoire'
       )
 WHERE chambre = 'UE' AND titre ~ ' — amendement \S+ \(accord provisoire\)';
"""


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0030_scrutin_periode"),
    ]

    operations = [
        migrations.RunSQL(sql=RETITRER, reverse_sql=migrations.RunSQL.noop),
    ]
