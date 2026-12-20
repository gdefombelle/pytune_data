\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \gset
DO $pre$
BEGIN
    IF to_regclass('manufacturer') IS NULL OR to_regclass('pytune_schema_migrations') IS NULL THEN
        RAISE EXCEPTION 'manufacturer et pytune_schema_migrations requis dans %', current_schema();
    END IF;
END
$pre$;
\if :{?confirm}
\else
\set confirm non
\endif
SELECT :'confirm' = 'oui' AS confirme \gset
\if :confirme
\else
DO $$ BEGIN RAISE EXCEPTION 'Retour arrière refusé : utiliser -v confirm=oui'; END $$;
\endif
LOCK TABLE manufacturer IN ACCESS EXCLUSIVE MODE;
DO $guard$
BEGIN
    IF EXISTS (SELECT FROM manufacturer WHERE originated_by = 'ref_2017') THEN
        RAISE EXCEPTION 'Lancer d’abord rollback_ref_import.sql, des fabricants ref_2017 existent encore';
    END IF;
END
$guard$;
SELECT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261220_manufacturer_sources') AS appliquee \gset
\if :appliquee
\echo Attention, les alias et toutes les données des colonnes ajoutées par D01 seront perdus.
DROP TABLE IF EXISTS manufacturer_alias;
DROP INDEX IF EXISTS manufacturer_match_key_idx, manufacturer_source_key_uidx;
ALTER TABLE manufacturer
    DROP CONSTRAINT IF EXISTS manufacturer_made_by_fk,
    DROP CONSTRAINT IF EXISTS manufacturer_made_by_ck,
    DROP CONSTRAINT IF EXISTS manufacturer_founded_year_ck,
    DROP CONSTRAINT IF EXISTS manufacturer_closed_year_ck,
    DROP COLUMN IF EXISTS match_key,
    DROP COLUMN IF EXISTS is_white_label,
    DROP COLUMN IF EXISTS made_by_id,
    DROP COLUMN IF EXISTS founded_year,
    DROP COLUMN IF EXISTS closed_year,
    DROP COLUMN IF EXISTS source,
    DROP COLUMN IF EXISTS source_ref,
    DROP COLUMN IF EXISTS source_key;
DELETE FROM pytune_schema_migrations WHERE id = '20261220_manufacturer_sources';
\else
\echo Migration absente, aucune modification.
\endif
COMMIT;
