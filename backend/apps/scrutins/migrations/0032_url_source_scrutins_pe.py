from django.db import migrations

# Les scrutins PE déjà en base ne repassent par l'import que dans sa fenêtre
# glissante : on leur donne ici la même URL que `pe.url_votes_nominaux`,
# construite depuis la date de séance (mandature 10, la seule importée).
REMPLIR = """
UPDATE scrutins_scrutin
   SET url_source = 'https://www.europarl.europa.eu/doceo/document/PV-10-'
                    || to_char(date_scrutin, 'YYYY-MM-DD') || '-RCV_FR.html'
 WHERE chambre = 'UE' AND url_source = '';
"""


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0031_vote_final_accord_provisoire_pe"),
    ]

    operations = [
        migrations.RunSQL(sql=REMPLIR, reverse_sql=migrations.RunSQL.noop),
    ]
