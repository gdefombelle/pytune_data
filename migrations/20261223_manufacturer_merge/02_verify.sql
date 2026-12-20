\set ON_ERROR_STOP on
BEGIN READ ONLY;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \gset
WITH objets AS (
    SELECT 'table' AS genre, 'manufacturer_fact'::regclass AS modele, to_regclass('manufacturer_merge') AS cible
    UNION ALL
    SELECT 'séquence', pg_get_serial_sequence('manufacturer_fact', 'id')::regclass,
           CASE WHEN to_regclass('manufacturer_merge') IS NOT NULL
                THEN pg_get_serial_sequence('manufacturer_merge', 'id')::regclass END
), droits AS (
    SELECT o.genre, c.oid, a.grantee, a.privilege_type, a.is_grantable
    FROM objets o JOIN pg_class c ON c.oid IN (o.modele, o.cible)
    CROSS JOIN LATERAL aclexplode(c.relacl) a WHERE a.grantee <> c.relowner
), colonnes(nom, type_attendu) AS (VALUES
    ('id', 'integer'), ('dup_id', 'integer'), ('hist_id', 'integer'),
    ('dup_row', 'jsonb'), ('moved', 'jsonb'), ('merged_at', 'timestamp with time zone')
), tests(controle, valide) AS (
    SELECT 'Propriétaire et droits de la ' || o.genre,
           m.relowner = c.relowner AND NOT EXISTS (
               SELECT FROM droits d WHERE d.genre = o.genre
               GROUP BY d.grantee, d.privilege_type, d.is_grantable HAVING count(DISTINCT d.oid) <> 2
           )
    FROM objets o LEFT JOIN pg_class m ON m.oid = o.modele LEFT JOIN pg_class c ON c.oid = o.cible
    UNION ALL SELECT 'Colonnes et identité', NOT EXISTS (
        SELECT FROM colonnes k LEFT JOIN pg_attribute a
          ON a.attrelid = to_regclass('manufacturer_merge') AND a.attname = k.nom AND NOT a.attisdropped
        WHERE a.attnum IS NULL OR NOT a.attnotnull OR format_type(a.atttypid, a.atttypmod) <> k.type_attendu
           OR (k.nom = 'id' AND a.attidentity <> 'a')
    )
    UNION ALL SELECT 'Doublon unique sans clé étrangère', EXISTS (
        SELECT FROM pg_constraint WHERE conrelid = to_regclass('manufacturer_merge')
          AND contype = 'u' AND pg_get_constraintdef(oid) = 'UNIQUE (dup_id)'
    ) AND NOT EXISTS (
        SELECT FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
        WHERE c.conrelid = to_regclass('manufacturer_merge') AND c.contype = 'f' AND a.attname = 'dup_id'
    )
    UNION ALL SELECT 'Fabricant conservé protégé', EXISTS (
        SELECT FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid
        WHERE c.conrelid = to_regclass('manufacturer_merge') AND c.confrelid = 'manufacturer'::regclass
          AND c.contype = 'f' AND c.confdeltype = 'r' AND a.attname = 'hist_id' AND c.conkey = ARRAY[a.attnum]
    )
    UNION ALL SELECT 'Suivi', EXISTS (
        SELECT FROM pytune_schema_migrations WHERE id = '20261223_manufacturer_merge'
    )
)
SELECT controle, CASE WHEN valide THEN 'OK' ELSE 'ÉCHEC' END AS resultat FROM tests ORDER BY controle;
ROLLBACK;
