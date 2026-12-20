\set ON_ERROR_STOP on
BEGIN READ ONLY;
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
DO $pre$
BEGIN
    IF to_regclass('pianomodel') IS NULL OR to_regclass('piano_images') IS NULL
       OR to_regclass('manufacturer_serial_numbers') IS NULL THEN
        RAISE EXCEPTION 'Les trois tables référençant manufacturer sont requises';
    END IF;
END
$pre$;
SELECT version(), current_schema(), current_user;
SELECT pg_get_userbyid(relowner) AS proprietaire, relacl AS droits
FROM pg_class WHERE oid = 'manufacturer'::regclass;
SELECT column_name, data_type, character_maximum_length, is_nullable, column_default
FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'manufacturer'
ORDER BY ordinal_position;
SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = 'manufacturer'::regclass;
SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema() AND tablename = 'manufacturer';
SELECT tgname, pg_get_triggerdef(oid) FROM pg_trigger WHERE tgrelid = 'manufacturer'::regclass AND NOT tgisinternal;
SELECT count(*) AS total, max(id) AS dernier_id, max(length(company)) AS longueur_max FROM manufacturer;
SELECT grouping(originated_by) AS toutes_origines, grouping(status) AS tous_statuts,
       originated_by, status, count(*) FROM manufacturer
GROUP BY GROUPING SETS ((originated_by, status), (originated_by), (status))
ORDER BY grouping(originated_by, status), originated_by, status;
SELECT count(*) AS noms_normalises_en_double
FROM (SELECT normalized_name FROM manufacturer GROUP BY normalized_name HAVING count(*) > 1) AS doublons;
SELECT 'pianomodel' AS relation, count(*) FROM pianomodel WHERE manufacturer_id IS NOT NULL
UNION ALL SELECT 'piano_images', count(*) FROM piano_images WHERE manufacturer_id IS NOT NULL
UNION ALL SELECT 'manufacturer_serial_numbers', count(*) FROM manufacturer_serial_numbers WHERE manufacturer_id IS NOT NULL;
SELECT e.nom, x.extversion FROM (VALUES ('unaccent'), ('pg_trgm')) e(nom)
LEFT JOIN pg_extension x ON x.extname = e.nom;
SELECT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261220_manufacturer_sources') AS appliquee;
ROLLBACK;
