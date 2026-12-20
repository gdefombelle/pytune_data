\set ON_ERROR_STOP on
BEGIN READ ONLY;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
WITH objects AS (
    SELECT 'manufacturer'::regclass AS parent, to_regclass('manufacturer_fact') AS facts
), acl AS (
    SELECT c.oid, a.grantee, a.privilege_type, a.is_grantable
    FROM objects CROSS JOIN pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) AS a
    WHERE c.oid IN (parent, facts) AND a.grantee <> c.relowner
)
SELECT controle, CASE WHEN valide THEN 'OK' ELSE 'ÉCHEC' END AS resultat
FROM (
    SELECT 'Table et propriétaire' AS controle, EXISTS (
        SELECT FROM objects, pg_class m, pg_class f
        WHERE m.oid = parent AND f.oid = facts AND m.relowner = f.relowner
    ) AS valide
    UNION ALL SELECT 'Identité et séquence', EXISTS (
        SELECT FROM objects, pg_attribute a, pg_depend d, pg_class s, pg_class f
        WHERE a.attrelid = facts AND a.attname = 'id' AND a.attidentity = 'a'
          AND d.refobjid = facts AND d.refobjsubid = a.attnum AND d.deptype = 'i'
          AND s.oid = d.objid AND s.relkind = 'S' AND f.oid = facts AND s.relowner = f.relowner
    )
    UNION ALL SELECT 'Référence en cascade', EXISTS (
        SELECT FROM objects, pg_constraint
        WHERE conrelid = facts AND confrelid = parent AND contype = 'f' AND confdeltype = 'c'
    )
    UNION ALL SELECT 'Unicité des faits', EXISTS (
        SELECT FROM objects, pg_constraint
        WHERE conrelid = facts AND contype = 'u'
          AND pg_get_constraintdef(oid) = 'UNIQUE (manufacturer_id, field, source)'
    )
    UNION ALL SELECT 'Droits de manufacturer', EXISTS (SELECT FROM objects WHERE facts IS NOT NULL) AND NOT EXISTS (
        SELECT grantee, privilege_type, is_grantable FROM acl, objects WHERE oid = parent
        EXCEPT
        SELECT grantee, privilege_type, is_grantable FROM acl, objects WHERE oid = facts
    )
    UNION ALL SELECT 'Suivi', EXISTS (
        SELECT FROM pytune_schema_migrations WHERE id = '20261221_manufacturer_facts'
    )
) AS tests;
ROLLBACK;
