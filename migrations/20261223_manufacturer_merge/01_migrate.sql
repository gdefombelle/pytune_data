\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \gset
DO $pre$
BEGIN
    IF to_regclass('manufacturer') IS NULL OR to_regclass('manufacturer_fact') IS NULL
       OR to_regclass('pytune_schema_migrations') IS NULL THEN
        RAISE EXCEPTION 'Appliquer d’abord 20261221_manufacturer_facts';
    END IF;
    IF NOT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261221_manufacturer_facts') THEN
        RAISE EXCEPTION 'Appliquer d’abord 20261221_manufacturer_facts';
    END IF;
END
$pre$;
LOCK TABLE manufacturer IN SHARE ROW EXCLUSIVE MODE;
SELECT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261223_manufacturer_merge') AS appliquee \gset
\if :appliquee
\echo Migration déjà inscrite, aucune modification.
\else
CREATE TABLE manufacturer_merge (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dup_id integer NOT NULL UNIQUE,
    hist_id integer NOT NULL REFERENCES manufacturer(id) ON DELETE RESTRICT,
    dup_row jsonb NOT NULL CHECK (jsonb_typeof(dup_row) = 'object'),
    moved jsonb NOT NULL CHECK (jsonb_typeof(moved) = 'object'),
    merged_at timestamptz NOT NULL DEFAULT now(),
    CHECK (dup_id <> hist_id)
);

DO $acl$
DECLARE
    proprietaire oid;
    objet record;
    droit record;
    destinataire text;
BEGIN
    SELECT relowner INTO proprietaire FROM pg_class WHERE oid = 'manufacturer_fact'::regclass;
    -- Le changement de propriétaire se propage à la séquence d'identité.
    EXECUTE format('ALTER TABLE manufacturer_merge OWNER TO %I', pg_get_userbyid(proprietaire));
    FOR objet IN
        SELECT * FROM (VALUES
            ('TABLE', 'manufacturer_fact'::regclass, 'manufacturer_merge'::regclass),
            ('SEQUENCE', pg_get_serial_sequence('manufacturer_fact', 'id')::regclass,
                         pg_get_serial_sequence('manufacturer_merge', 'id')::regclass)
        ) AS objets(genre, modele, cible)
    LOOP
        IF objet.modele IS NULL OR objet.cible IS NULL THEN
            RAISE EXCEPTION 'Séquence d’identité absente';
        END IF;
        -- Les droits par défaut du créateur peuvent différer de ceux de D02.
        FOR droit IN
            SELECT DISTINCT a.grantee
            FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a
            WHERE c.oid = objet.cible AND a.grantee <> c.relowner
        LOOP
            destinataire := CASE WHEN droit.grantee = 0 THEN 'PUBLIC'
                                 ELSE quote_ident(pg_get_userbyid(droit.grantee)) END;
            EXECUTE format('REVOKE ALL ON %s %s FROM %s', objet.genre, objet.cible, destinataire);
        END LOOP;
        FOR droit IN
            SELECT a.grantee, a.privilege_type, a.is_grantable
            FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a
            WHERE c.oid = objet.modele AND a.grantee <> c.relowner
        LOOP
            destinataire := CASE WHEN droit.grantee = 0 THEN 'PUBLIC'
                                 ELSE quote_ident(pg_get_userbyid(droit.grantee)) END;
            EXECUTE format('GRANT %s ON %s %s TO %s%s', droit.privilege_type, objet.genre,
                           objet.cible, destinataire, CASE WHEN droit.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END);
        END LOOP;
    END LOOP;
END
$acl$;
INSERT INTO pytune_schema_migrations (id) VALUES ('20261223_manufacturer_merge');
\endif
COMMIT;
