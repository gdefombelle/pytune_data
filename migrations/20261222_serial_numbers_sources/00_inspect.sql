\set ON_ERROR_STOP on
BEGIN READ ONLY;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \gset

SELECT current_schema(), current_user, pg_get_userbyid(relowner) AS proprietaire, relacl AS droits
FROM pg_class WHERE oid = 'manufacturer_serial_numbers'::regclass;
SELECT column_name, data_type, character_maximum_length, is_nullable, column_default
FROM information_schema.columns
WHERE table_schema = current_schema() AND table_name = 'manufacturer_serial_numbers'
ORDER BY ordinal_position;
SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint
WHERE conrelid = 'manufacturer_serial_numbers'::regclass;
SELECT tgname, tgenabled, pg_get_triggerdef(oid) FROM pg_trigger
WHERE tgrelid = 'manufacturer_serial_numbers'::regclass AND NOT tgisinternal;

-- Les colonnes INCLUDE ne sont pas des clés de recherche.
SELECT c.relname AS nom, pg_get_indexdef(i.indexrelid) AS definition,
       am.amname = 'btree' AND i.indisvalid AND i.indisready AND i.indpred IS NULL
       AND i.indnkeyatts >= 2 AND i.indkey[0] = m.attnum AND i.indkey[1] = n.attnum AS reutilisable
FROM pg_index i
JOIN pg_class c ON c.oid = i.indexrelid
JOIN pg_am am ON am.oid = c.relam
JOIN pg_attribute m ON m.attrelid = i.indrelid AND m.attname = 'manufacturer_id'
JOIN pg_attribute n ON n.attrelid = i.indrelid AND n.attname = 'serial_number_int'
WHERE i.indrelid = 'manufacturer_serial_numbers'::regclass
ORDER BY c.relname;

SELECT count(*) AS lignes, count(DISTINCT manufacturer_id) AS fabricants, max(id) AS dernier_id
FROM manufacturer_serial_numbers;
SELECT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261222_serial_numbers_sources') AS appliquee;
ROLLBACK;
