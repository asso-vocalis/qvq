from django.db import migrations, models

# Les scrutins déjà en base ne repasseront pas tous par l'import (législatures
# et sessions closes, importées une fois à la main) : on lit leur période dans
# l'identifiant source, là où elle se trouvait jusqu'ici. AN : « 5L<n>V » dans
# l'uid (VTANR5L17V123, VTCGR5L16V1 pour le Congrès) ; Sénat : « senat-<session>-<numéro> ».
REMPLIR = """
UPDATE scrutins_scrutin
   SET periode = substring(identifiant_source from '5L([0-9]+)V')
 WHERE chambre = 'AN' AND identifiant_source ~ '5L[0-9]+V';
UPDATE scrutins_scrutin
   SET periode = substring(identifiant_source from '^senat-([0-9]{4})-')
 WHERE chambre = 'SENAT' AND identifiant_source ~ '^senat-[0-9]{4}-';
"""


class Migration(migrations.Migration):

    dependencies = [
        ("scrutins", "0029_recherche_trigramme"),
    ]

    operations = [
        migrations.AddField(
            model_name="scrutin",
            name="periode",
            field=models.CharField(blank=True, max_length=4),
        ),
        migrations.RunSQL(sql=REMPLIR, reverse_sql=migrations.RunSQL.noop),
        migrations.AddIndex(
            model_name="scrutin",
            index=models.Index(fields=["chambre", "periode", "date_scrutin"], name="scrutin_periode_idx"),
        ),
    ]
