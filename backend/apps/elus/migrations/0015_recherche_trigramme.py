from django.contrib.postgres.operations import TrigramExtension
from django.db import migrations

# Fonction C, créée par le superuser (backend/scripts/prerequis_superuser.sql) :
# le rôle applicatif ne le peut pas. Absente, la migration s'arrête avec la
# marche à suivre plutôt que sur une erreur obscure à la création des index.
VERIFIER_FONCTION_C = """
DO $do$
BEGIN
    IF to_regprocedure('public.qvq_unaccent_dict(regdictionary, text)') IS NULL THEN
        RAISE EXCEPTION 'Fonction public.qvq_unaccent_dict absente : appliquer '
            'backend/scripts/prerequis_superuser.sql en superuser postgres '
            '(README, « Prérequis superuser »), puis relancer migrate.';
    END IF;
END
$do$;
"""

# Enveloppe à un argument, celle qu'appellent le lookup `__sans_accent` et les
# index. Écrite en SQL et IMMUTABLE comme la fonction qu'elle appelle : c'est
# ce qui permet à PostgreSQL de l'« inliner », donc de la remplacer par son
# corps dans les requêtes et les index. Une enveloppe IMMUTABLE autour de
# unaccent() (STABLE) n'est jamais inlinée : mesurée 5 fois plus lente par
# ligne, elle aurait ralenti toutes les recherches trop courtes pour un index
# trigramme (moins de trois lettres, en cours de frappe). Noms qualifiés
# (`public.`) : les opérations de maintenance (REINDEX, VACUUM) tournent avec
# un search_path restreint.
ENVELOPPE = """
CREATE FUNCTION public.qvq_unaccent(text) RETURNS text
    LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT
    AS $$ SELECT public.qvq_unaccent_dict('public.unaccent'::regdictionary, $1) $$;
"""


class Migration(migrations.Migration):
    """
    Prérequis des index de recherche textuelle (voir config/recherche.py) :
    l'extension pg_trgm et la fonction qvq_unaccent(). Ici, à côté de
    l'extension unaccent (0008), parce qu'elle sert à toutes les apps.
    """

    dependencies = [
        ("elus", "0014_alias_departements_pacifique"),
    ]

    operations = [
        # Extension « trusted » (PostgreSQL 13+), comme unaccent : le rôle
        # applicatif `qvq`, propriétaire de la base, peut la créer lui-même.
        TrigramExtension(),
        migrations.RunSQL(sql=VERIFIER_FONCTION_C, reverse_sql=migrations.RunSQL.noop),
        migrations.RunSQL(sql=ENVELOPPE, reverse_sql="DROP FUNCTION public.qvq_unaccent(text);"),
    ]
