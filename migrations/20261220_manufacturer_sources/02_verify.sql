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
WITH colonnes(relation, nom, type_attendu, obligatoire) AS (VALUES
    ('manufacturer','match_key','character varying(120)',false),
    ('manufacturer','is_white_label','boolean',true),
    ('manufacturer','made_by_id','integer',false),
    ('manufacturer','founded_year','smallint',false),
    ('manufacturer','closed_year','smallint',false),
    ('manufacturer','source','character varying(40)',false),
    ('manufacturer','source_ref','character varying(40)',false),
    ('manufacturer','source_key','character varying(80)',false),
    ('manufacturer_alias','id','integer',true),
    ('manufacturer_alias','manufacturer_id','integer',true),
    ('manufacturer_alias','alias','character varying(120)',true),
    ('manufacturer_alias','match_key','character varying(120)',true),
    ('manufacturer_alias','kind','character varying(20)',true),
    ('manufacturer_alias','source','character varying(40)',false),
    ('manufacturer_alias','created_at','timestamp with time zone',true)
), objets AS (
    SELECT to_regclass('manufacturer_alias') AS alias_oid,
           CASE WHEN to_regclass('manufacturer_alias') IS NOT NULL THEN
               pg_get_serial_sequence('manufacturer_alias','id')::regclass END AS seq_oid,
           (SELECT relowner FROM pg_class WHERE oid = 'manufacturer'::regclass) AS titulaire
), tests(controle, valide) AS (
    SELECT c.relation || '.' || c.nom, a.attnotnull = c.obligatoire
           AND format_type(a.atttypid, a.atttypmod) = c.type_attendu
           AND CASE c.nom
               WHEN 'is_white_label' THEN pg_get_expr(d.adbin,d.adrelid) = 'false'
               WHEN 'id' THEN a.attidentity = 'a'
               WHEN 'created_at' THEN pg_get_expr(d.adbin,d.adrelid) = 'now()'
               ELSE d.oid IS NULL END
    FROM colonnes c LEFT JOIN pg_attribute a ON a.attrelid = to_regclass(c.relation)
        AND a.attname = c.nom AND NOT a.attisdropped
    LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
    UNION ALL
    SELECT i.nom, x.indisvalid AND x.indisunique = i.unique_attendu
        AND x.indrelid = to_regclass(i.relation) AND x.indnkeyatts = 1
        AND pg_get_indexdef(x.indexrelid, 1, true) = i.colonne
        AND CASE WHEN i.unique_attendu THEN pg_get_expr(x.indpred, x.indrelid) = '(source_key IS NOT NULL)'
                 ELSE x.indpred IS NULL END
    FROM (VALUES
        ('manufacturer_match_key_idx','manufacturer','match_key',false),
        ('manufacturer_source_key_uidx','manufacturer','source_key',true),
        ('manufacturer_alias_match_key_idx','manufacturer_alias','match_key',false)
    ) AS i(nom,relation,colonne,unique_attendu) LEFT JOIN pg_index x ON x.indexrelid = to_regclass(i.nom)
    UNION ALL
    SELECT k.nom, c.convalidated AND pg_get_constraintdef(c.oid) LIKE k.motif
    FROM (VALUES
        ('manufacturer','manufacturer_made_by_fk','FOREIGN KEY (made_by_id) REFERENCES manufacturer(id) ON DELETE SET NULL'),
        ('manufacturer','manufacturer_made_by_ck','CHECK %made_by_id IS DISTINCT FROM id%'),
        ('manufacturer','manufacturer_founded_year_ck','CHECK %founded_year%1600%founded_year%2100%'),
        ('manufacturer','manufacturer_closed_year_ck','CHECK %closed_year%1600%closed_year%2100%'),
        ('manufacturer_alias','manufacturer_alias_pkey','PRIMARY KEY (id)'),
        ('manufacturer_alias','manufacturer_alias_manufacturer_id_fkey','FOREIGN KEY (manufacturer_id) REFERENCES manufacturer(id) ON DELETE CASCADE'),
        ('manufacturer_alias','manufacturer_alias_kind_check','CHECK %kind%see%spelling%former_name%'),
        ('manufacturer_alias','manufacturer_alias_manufacturer_id_match_key_key','UNIQUE (manufacturer_id, match_key)')
    ) AS k(relation,nom,motif) LEFT JOIN pg_constraint c ON c.conrelid = to_regclass(k.relation) AND c.conname = k.nom
    UNION ALL SELECT 'Table et propriétaire', EXISTS (
        SELECT FROM pg_class WHERE oid = alias_oid AND relkind = 'r' AND relowner = titulaire) FROM objets
    UNION ALL SELECT 'Séquence et propriétaire', EXISTS (
        SELECT FROM pg_class WHERE oid = seq_oid AND relkind = 'S' AND relowner = titulaire) FROM objets
    UNION ALL
    SELECT 'Droits ' || r.rolname,
           CASE WHEN r.rolname = 'pytune_readonly' THEN has_table_privilege(r.oid, alias_oid, 'SELECT')
               AND NOT has_table_privilege(r.oid, alias_oid, 'INSERT,UPDATE,DELETE,TRUNCATE')
           ELSE has_sequence_privilege(r.oid, seq_oid, 'USAGE') AND NOT EXISTS (
               SELECT FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER']) t(priv)
               WHERE NOT has_table_privilege(r.oid, alias_oid, t.priv)) END
    FROM pg_roles r CROSS JOIN objets WHERE r.rolname IN ('fastapi_user','config_manager','pytune_readonly')
    UNION ALL SELECT 'Suivi', EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261220_manufacturer_sources')
)
SELECT controle, CASE WHEN valide THEN 'OK' ELSE 'ÉCHEC' END AS resultat FROM tests ORDER BY controle;
ROLLBACK;
