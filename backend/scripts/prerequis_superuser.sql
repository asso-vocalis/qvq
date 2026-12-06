-- Ce que seul un superuser peut créer dans la base de l'application : le rôle
-- applicatif `qvq` n'est pas superuser (voir docs/architecture.md,
-- « Séparation des rôles PostgreSQL »), il crée tout le reste lui-même par
-- les migrations. Source unique, idempotente, appliquée :
--   - à la base `qvq` d'un volume neuf, par docker/postgres/10-init-qvq-role.sh ;
--   - à la base de test, par backend/scripts/preparer_base_test.py (verifier.sh
--     et CI), pour que les tests tournent avec les droits de la production ;
--   - à la main sur la base existante quand ce fichier change (README,
--     « Prérequis superuser »).

-- Pas « trusted » : `qvq` obtient « permission denied to create extension
-- postgis ». Une fois créée ici, CreateExtension("postgis") dans les
-- migrations devient un no-op que `qvq` peut exécuter.
CREATE EXTENSION IF NOT EXISTS postgis;

-- Recherche sans accent indexable (backend/config/recherche.py) : une
-- fonction en C ne peut être créée que par un superuser. Même bibliothèque
-- qu'unaccent(), mais déclarée IMMUTABLE (unaccent() est STABLE), ce qui
-- permet de l'indexer ; l'enveloppe SQL qvq_unaccent(text) qui l'appelle est
-- créée par la migration apps/elus/migrations/0015_recherche_trigramme.py.
-- Ne dépend pas de l'extension unaccent pour être créée (le dictionnaire,
-- lui, vient de l'extension, créée par la migration 0008).
CREATE OR REPLACE FUNCTION public.qvq_unaccent_dict(regdictionary, text) RETURNS text
    LANGUAGE c IMMUTABLE PARALLEL SAFE STRICT
    AS '$libdir/unaccent', 'unaccent_dict';
