\set ON_ERROR_STOP on
BEGIN;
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
LOCK TABLE manufacturer IN ACCESS EXCLUSIVE MODE;
SELECT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261220_manufacturer_sources') AS appliquee \gset
\if :appliquee
\echo Migration déjà inscrite, aucune modification.
\else
DO $pre$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'manufacturer'::regclass AND attname = 'id'
                   AND atttypid = 'integer'::regtype AND NOT attisdropped) THEN
        RAISE EXCEPTION 'La migration requiert manufacturer.id de type integer';
    END IF;
    -- Ne pas adopter un objet existant que le retour arrière risquerait ensuite de supprimer.
    IF EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'manufacturer'::regclass AND NOT attisdropped
               AND attname IN ('match_key','is_white_label','made_by_id','founded_year','closed_year',
                               'source','source_ref','source_key'))
       OR EXISTS (SELECT FROM pg_class WHERE relnamespace = current_schema()::regnamespace
                  AND relname IN ('manufacturer_alias','manufacturer_match_key_idx',
                                  'manufacturer_source_key_uidx','manufacturer_alias_match_key_idx'))
       OR EXISTS (SELECT FROM pg_constraint WHERE conrelid = 'manufacturer'::regclass
                  AND conname IN ('manufacturer_made_by_fk','manufacturer_made_by_ck',
                                  'manufacturer_founded_year_ck','manufacturer_closed_year_ck')) THEN
        RAISE EXCEPTION 'Objet de la migration déjà présent sans suivi, vérifier le schéma avant toute reprise';
    END IF;
END
$pre$;

ALTER TABLE manufacturer
    ADD COLUMN IF NOT EXISTS match_key varchar(120),
    ADD COLUMN IF NOT EXISTS is_white_label boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS made_by_id integer,
    ADD COLUMN IF NOT EXISTS founded_year smallint,
    ADD COLUMN IF NOT EXISTS closed_year smallint,
    ADD COLUMN IF NOT EXISTS source varchar(40),
    ADD COLUMN IF NOT EXISTS source_ref varchar(40),
    ADD COLUMN IF NOT EXISTS source_key varchar(80);

DO $constraints$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid = 'manufacturer'::regclass AND conname = 'manufacturer_made_by_fk') THEN
        ALTER TABLE manufacturer ADD CONSTRAINT manufacturer_made_by_fk
            FOREIGN KEY (made_by_id) REFERENCES manufacturer(id) ON DELETE SET NULL;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid = 'manufacturer'::regclass AND conname = 'manufacturer_made_by_ck') THEN
        ALTER TABLE manufacturer ADD CONSTRAINT manufacturer_made_by_ck CHECK (made_by_id IS DISTINCT FROM id);
    END IF;
    IF NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid = 'manufacturer'::regclass AND conname = 'manufacturer_founded_year_ck') THEN
        ALTER TABLE manufacturer ADD CONSTRAINT manufacturer_founded_year_ck CHECK (founded_year BETWEEN 1600 AND 2100);
    END IF;
    IF NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid = 'manufacturer'::regclass AND conname = 'manufacturer_closed_year_ck') THEN
        ALTER TABLE manufacturer ADD CONSTRAINT manufacturer_closed_year_ck CHECK (closed_year BETWEEN 1600 AND 2100);
    END IF;
END
$constraints$;

CREATE INDEX manufacturer_match_key_idx ON manufacturer (match_key);
CREATE UNIQUE INDEX manufacturer_source_key_uidx ON manufacturer (source_key) WHERE source_key IS NOT NULL;

CREATE TABLE manufacturer_alias (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    manufacturer_id integer NOT NULL REFERENCES manufacturer(id) ON DELETE CASCADE,
    alias varchar(120) NOT NULL,
    match_key varchar(120) NOT NULL,
    kind varchar(20) NOT NULL CHECK (kind IN ('see','spelling','former_name')),
    source varchar(40),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (manufacturer_id, match_key)
);
CREATE INDEX manufacturer_alias_match_key_idx ON manufacturer_alias (match_key);

DO $acl$
DECLARE
    proprietaire name;
    seq regclass;
    lecteur name;
BEGIN
    SELECT pg_get_userbyid(relowner) INTO proprietaire FROM pg_class WHERE oid = 'manufacturer'::regclass;
    -- Le changement de propriétaire se propage à la séquence IDENTITY dépendante.
    EXECUTE format('ALTER TABLE manufacturer_alias OWNER TO %I', proprietaire);
    seq := pg_get_serial_sequence('manufacturer_alias', 'id')::regclass;
    IF (SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = seq) IS DISTINCT FROM proprietaire THEN
        RAISE EXCEPTION 'Propriétaire incorrect de la séquence de manufacturer_alias';
    END IF;
    FOR lecteur IN SELECT rolname FROM pg_roles WHERE rolname IN ('fastapi_user','config_manager') LOOP
        EXECUTE format('GRANT ALL ON TABLE manufacturer_alias TO %I', lecteur);
        EXECUTE format('GRANT USAGE ON SEQUENCE %s TO %I', seq, lecteur);
    END LOOP;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'pytune_readonly') THEN
        GRANT SELECT ON TABLE manufacturer_alias TO pytune_readonly;
    END IF;
END
$acl$;
INSERT INTO pytune_schema_migrations (id) VALUES ('20261220_manufacturer_sources');
\endif
COMMIT;
