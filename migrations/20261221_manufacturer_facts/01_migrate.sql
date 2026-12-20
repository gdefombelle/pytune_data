\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \gset
DO $pre$
BEGIN
    IF to_regclass('manufacturer') IS NULL OR to_regclass('pytune_schema_migrations') IS NULL
       OR NOT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261220_manufacturer_sources') THEN
        RAISE EXCEPTION 'Appliquer d’abord 20261220_manufacturer_sources';
    END IF;
END
$pre$;
LOCK TABLE manufacturer IN SHARE ROW EXCLUSIVE MODE;
SELECT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261221_manufacturer_facts') AS appliquee \gset
\if :appliquee
\echo Migration déjà inscrite, aucune modification.
\else
CREATE TABLE manufacturer_fact (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    manufacturer_id integer NOT NULL REFERENCES manufacturer(id) ON DELETE CASCADE,
    field text NOT NULL CHECK (field IN ('place', 'country', 'years_active', 'founded_year',
        'closed_year', 'permanently_closed', 'acquired_by', 'successor', 'notes')),
    value text NOT NULL CHECK (value <> ''),
    source text NOT NULL CHECK (source IN ('ref_2017', 'aps', 'notes', 'generated')),
    source_url text,
    confidence smallint NOT NULL CHECK (confidence BETWEEN 0 AND 100),
    applied boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (manufacturer_id, field, source),
    CHECK ((field = 'notes') = (source = 'generated')),
    CHECK (source <> 'notes' OR field = 'acquired_by'),
    CHECK (field <> 'notes' OR (char_length(value) <= 600 AND left(value, 7) = '[facts]'))
);

DO $acl$
DECLARE
    owner_oid oid;
    sequence_name regclass;
    permission record;
    recipient text;
BEGIN
    SELECT relowner INTO owner_oid FROM pg_class WHERE oid = 'manufacturer'::regclass;
    EXECUTE format('ALTER TABLE manufacturer_fact OWNER TO %I', pg_get_userbyid(owner_oid));
    sequence_name := pg_get_serial_sequence('manufacturer_fact', 'id')::regclass;
    FOR permission IN
        SELECT acl.grantee, acl.privilege_type, acl.is_grantable
        FROM pg_class AS c CROSS JOIN LATERAL aclexplode(c.relacl) AS acl
        WHERE c.oid = 'manufacturer'::regclass AND acl.grantee <> owner_oid
    LOOP
        recipient := CASE WHEN permission.grantee = 0 THEN 'PUBLIC'
                          ELSE quote_ident(pg_get_userbyid(permission.grantee)) END;
        EXECUTE format('GRANT %s ON TABLE manufacturer_fact TO %s%s', permission.privilege_type,
                       recipient, CASE WHEN permission.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END);
        IF permission.privilege_type = 'INSERT' THEN
            EXECUTE format('GRANT USAGE ON SEQUENCE %s TO %s', sequence_name, recipient);
        END IF;
    END LOOP;
END
$acl$;
INSERT INTO pytune_schema_migrations (id) VALUES ('20261221_manufacturer_facts');
\endif
COMMIT;
