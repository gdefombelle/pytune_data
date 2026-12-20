\set ON_ERROR_STOP on
BEGIN READ ONLY;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \gset
WITH colonnes(nom, type_attendu, obligatoire) AS (VALUES
    ('source', 'character varying(40)', false),
    ('source_ref', 'character varying(40)', false),
    ('internal_only', 'boolean', true)
), tests(controle, valide) AS (
    SELECT c.nom, a.attnotnull = c.obligatoire
           AND format_type(a.atttypid, a.atttypmod) = c.type_attendu
           AND CASE WHEN c.nom = 'internal_only' THEN pg_get_expr(d.adbin, d.adrelid) = 'false'
                    ELSE d.oid IS NULL END
    FROM colonnes c
    LEFT JOIN pg_attribute a ON a.attrelid = 'manufacturer_serial_numbers'::regclass
        AND a.attname = c.nom AND NOT a.attisdropped
    LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
    UNION ALL SELECT 'Index de recherche', EXISTS (
        SELECT FROM pg_index i
        JOIN pg_class c ON c.oid = i.indexrelid
        JOIN pg_am am ON am.oid = c.relam
        JOIN pg_attribute m ON m.attrelid = i.indrelid AND m.attname = 'manufacturer_id'
        JOIN pg_attribute n ON n.attrelid = i.indrelid AND n.attname = 'serial_number_int'
        WHERE i.indrelid = 'manufacturer_serial_numbers'::regclass AND am.amname = 'btree'
          AND i.indisvalid AND i.indisready AND i.indpred IS NULL
          AND i.indnkeyatts >= 2 AND i.indkey[0] = m.attnum AND i.indkey[1] = n.attnum
    )
    UNION ALL SELECT 'Conversion des numéros', EXISTS (
        SELECT FROM pg_trigger WHERE tgrelid = 'manufacturer_serial_numbers'::regclass
          AND tgname = 'serial_number_conversion' AND tgenabled IN ('O', 'A')
    )
    UNION ALL SELECT 'Unicité', EXISTS (
        SELECT FROM pg_constraint WHERE conrelid = 'manufacturer_serial_numbers'::regclass
          AND conname = 'unique_manufacturer_serial_year' AND contype = 'u'
          AND convalidated AND NOT condeferrable
          AND pg_get_constraintdef(oid) = 'UNIQUE (manufacturer_id, serial_number, year)'
    )
    UNION ALL SELECT 'Suivi', EXISTS (
        SELECT FROM pytune_schema_migrations WHERE id = '20261222_serial_numbers_sources'
    )
)
SELECT controle, CASE WHEN valide THEN 'OK' ELSE 'ÉCHEC' END AS resultat FROM tests ORDER BY controle;
ROLLBACK;
