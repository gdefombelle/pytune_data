\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \gset
LOCK TABLE manufacturer_serial_numbers IN ACCESS EXCLUSIVE MODE;
SELECT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261222_serial_numbers_sources') AS appliquee \gset
\if :appliquee
\echo Migration déjà inscrite, aucune modification.
\else
DO $migration$
DECLARE
    cible regclass := 'manufacturer_serial_numbers'::regclass;
    proprietaire oid;
    droits aclitem[];
BEGIN
    SELECT relowner, relacl INTO proprietaire, droits FROM pg_class WHERE oid = cible;
    IF EXISTS (SELECT FROM pg_attribute WHERE attrelid = cible AND NOT attisdropped
               AND attname IN ('source', 'source_ref', 'internal_only')) THEN
        RAISE EXCEPTION 'Colonne de la migration déjà présente sans suivi, vérifier le schéma';
    END IF;

    ALTER TABLE manufacturer_serial_numbers
        ADD COLUMN source varchar(40),
        ADD COLUMN source_ref varchar(40),
        ADD COLUMN internal_only boolean NOT NULL DEFAULT false;

    IF NOT EXISTS (
        SELECT FROM pg_index i
        JOIN pg_class c ON c.oid = i.indexrelid
        JOIN pg_am am ON am.oid = c.relam
        JOIN pg_attribute m ON m.attrelid = i.indrelid AND m.attname = 'manufacturer_id'
        JOIN pg_attribute n ON n.attrelid = i.indrelid AND n.attname = 'serial_number_int'
        WHERE i.indrelid = cible AND am.amname = 'btree'
          AND i.indisvalid AND i.indisready AND i.indpred IS NULL
          AND i.indnkeyatts >= 2 AND i.indkey[0] = m.attnum AND i.indkey[1] = n.attnum
    ) THEN
        CREATE INDEX manufacturer_serial_numbers_lookup_idx
            ON manufacturer_serial_numbers (manufacturer_id, serial_number_int);
        COMMENT ON INDEX manufacturer_serial_numbers_lookup_idx IS '20261222_serial_numbers_sources';
    END IF;

    IF EXISTS (SELECT FROM pg_class WHERE oid = cible
               AND (relowner <> proprietaire OR relacl IS DISTINCT FROM droits)) THEN
        RAISE EXCEPTION 'Le propriétaire ou les droits de manufacturer_serial_numbers ont changé';
    END IF;
END
$migration$;
INSERT INTO pytune_schema_migrations (id) VALUES ('20261222_serial_numbers_sources');
\endif
COMMIT;
