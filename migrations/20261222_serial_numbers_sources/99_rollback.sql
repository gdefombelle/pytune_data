\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \gset
\if :{?confirm}
\else
\set confirm non
\endif
SELECT :'confirm' = 'oui' AS confirme \gset
\if :confirme
\else
DO $$ BEGIN RAISE EXCEPTION 'Retour arrière refusé : utiliser -v confirm=oui'; END $$;
\endif
LOCK TABLE manufacturer_serial_numbers IN ACCESS EXCLUSIVE MODE;
SELECT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261222_serial_numbers_sources') AS appliquee \gset
\if :appliquee
DO $guard$
BEGIN
    IF EXISTS (SELECT FROM manufacturer_serial_numbers WHERE source = 'ref_2017') THEN
        RAISE EXCEPTION 'Lancer d’abord rollback_serials.sql, des lignes ref_2017 existent encore';
    END IF;
    -- Conserver tout index préexistant, même si son nom est celui prévu par la migration.
    IF EXISTS (
        SELECT FROM pg_index WHERE indrelid = 'manufacturer_serial_numbers'::regclass
          AND indexrelid = to_regclass('manufacturer_serial_numbers_lookup_idx')
          AND obj_description(indexrelid, 'pg_class') = '20261222_serial_numbers_sources'
    ) THEN
        DROP INDEX manufacturer_serial_numbers_lookup_idx;
    END IF;
END
$guard$;
ALTER TABLE manufacturer_serial_numbers
    DROP COLUMN internal_only,
    DROP COLUMN source_ref,
    DROP COLUMN source;
DELETE FROM pytune_schema_migrations WHERE id = '20261222_serial_numbers_sources';
\else
\echo Migration absente, aucune modification.
\endif
COMMIT;
