\set ON_ERROR_STOP on
BEGIN READ ONLY;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \gset

SELECT current_schema(), current_user, relname, pg_get_userbyid(relowner) AS proprietaire, relacl AS droits
FROM pg_class WHERE oid IN (
    'manufacturer'::regclass, 'manufacturer_fact'::regclass,
    pg_get_serial_sequence('manufacturer_fact', 'id')::regclass, to_regclass('manufacturer_merge')
) ORDER BY relname;
SELECT id, applied_at FROM pytune_schema_migrations
WHERE id IN ('20261221_manufacturer_facts', '20261223_manufacturer_merge') ORDER BY id;
SELECT conrelid::regclass AS table_liee, conname, pg_get_constraintdef(oid) AS definition
FROM pg_constraint WHERE contype = 'f' AND confrelid = 'manufacturer'::regclass
ORDER BY conrelid, conname;
SELECT tgname, tgenabled, pg_get_triggerdef(oid) AS definition
FROM pg_trigger WHERE tgrelid = 'manufacturer'::regclass AND NOT tgisinternal
ORDER BY tgname;
ROLLBACK;
