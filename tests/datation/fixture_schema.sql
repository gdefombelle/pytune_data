\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
CREATE ROLE fastapi_user;
CREATE ROLE config_manager;
CREATE ROLE pytune_readonly;
CREATE ROLE fixture_owner;
GRANT USAGE, CREATE ON SCHEMA public TO fixture_owner;
CREATE EXTENSION unaccent;
CREATE EXTENSION pg_trgm;
SET LOCAL ROLE fixture_owner;
CREATE TABLE pytune_schema_migrations (id text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());
INSERT INTO pytune_schema_migrations (id) VALUES ('fixture_precedente');

CREATE TABLE public.manufacturer (
    id integer NOT NULL,
    company character varying(60) NOT NULL,
    place character varying(120),
    country character varying(50),
    years_active character varying(50),
    acquired_by text,
    permanently_closed boolean,
    notes text,
    wiki_url character varying(255),
    created_at timestamp with time zone DEFAULT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'::text) NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    normalized_name character varying(255) NOT NULL,
    originated_by character varying(255),
    status integer
);
COMMENT ON COLUMN public.manufacturer.status IS '-1 si pending ';
CREATE SEQUENCE public.manufacturer_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.manufacturer_id_seq OWNED BY public.manufacturer.id;
ALTER TABLE ONLY public.manufacturer ALTER COLUMN id SET DEFAULT nextval('public.manufacturer_id_seq'::regclass);
ALTER TABLE ONLY public.manufacturer ADD CONSTRAINT manufacturer_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.manufacturer ADD CONSTRAINT unique_company_originated_by UNIQUE (company, originated_by);
CREATE INDEX company_trgm_idx ON public.manufacturer USING gin (company public.gin_trgm_ops);
CREATE INDEX idx_manufacture_company_9055d3 ON public.manufacturer USING btree (company);
CREATE INDEX manufacturer_company_gin_trgm_idx ON public.manufacturer USING gin (company public.gin_trgm_ops);
CREATE INDEX normalized_name_trgm_idx ON public.manufacturer USING gin (normalized_name public.gin_trgm_ops);

CREATE FUNCTION public.normalize_company_name() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    -- Normaliser le nom de l'entreprise (enlever les accents)
    NEW.normalized_name := unaccent(NEW.company);
    RETURN NEW;
END;
$$;
CREATE FUNCTION public.trim_trailing_spaces_manufacturer() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    -- List of columns that need trailing spaces removed
    NEW.company := TRIM(BOTH FROM NEW.company);
    NEW.place := TRIM(BOTH FROM NEW.place);
    NEW.country := TRIM(BOTH FROM NEW.country);
    NEW.acquired_by := TRIM(BOTH FROM NEW.acquired_by);
    NEW.notes := TRIM(BOTH FROM NEW.notes);
    NEW.wiki_url := TRIM(BOTH FROM NEW.wiki_url);

    RETURN NEW;
END;
$$;
CREATE FUNCTION public.update_updated_at() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP AT TIME ZONE 'UTC';
    RETURN NEW;
END;
$$;
CREATE TRIGGER before_insert_or_update_manufacturer BEFORE INSERT OR UPDATE ON public.manufacturer
    FOR EACH ROW EXECUTE FUNCTION public.normalize_company_name();
CREATE TRIGGER trim_trailing_spaces_manufacturer_trigger BEFORE INSERT OR UPDATE ON public.manufacturer
    FOR EACH ROW EXECUTE FUNCTION public.trim_trailing_spaces_manufacturer();
CREATE TRIGGER set_updated_at BEFORE UPDATE ON public.manufacturer FOR EACH ROW EXECUTE FUNCTION public.update_updated_at();

GRANT ALL ON manufacturer TO fastapi_user, config_manager;
GRANT USAGE ON SEQUENCE manufacturer_id_seq TO fastapi_user, config_manager;
GRANT SELECT ON manufacturer TO pytune_readonly;
CREATE TABLE pianomodel (manufacturer_id integer REFERENCES manufacturer(id) ON DELETE CASCADE);
CREATE TABLE piano_images (manufacturer_id integer REFERENCES manufacturer(id) ON DELETE SET NULL);
CREATE SEQUENCE piano_serial_numbers_id_seq AS integer;
CREATE TABLE manufacturer_serial_numbers (
    id integer PRIMARY KEY DEFAULT nextval('piano_serial_numbers_id_seq'),
    manufacturer_id integer REFERENCES manufacturer(id) ON DELETE CASCADE,
    serial_number varchar(50) NOT NULL,
    year integer,
    notes text,
    kind smallint DEFAULT 0,
    serial_number_int integer,
    CONSTRAINT unique_manufacturer_serial_year UNIQUE (manufacturer_id, serial_number, year)
);
ALTER SEQUENCE piano_serial_numbers_id_seq OWNED BY manufacturer_serial_numbers.id;
CREATE FUNCTION convert_fixture_serial() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.serial_number_int := nullif(regexp_replace(NEW.serial_number, '[^0-9]', '', 'g'), '')::integer;
    RETURN NEW;
END;
$$;
CREATE TRIGGER serial_number_conversion BEFORE INSERT OR UPDATE OF serial_number
    ON manufacturer_serial_numbers FOR EACH ROW EXECUTE FUNCTION convert_fixture_serial();
GRANT ALL ON manufacturer_serial_numbers TO fastapi_user;
GRANT USAGE ON SEQUENCE piano_serial_numbers_id_seq TO fastapi_user;
GRANT SELECT ON manufacturer_serial_numbers TO pytune_readonly;
INSERT INTO manufacturer (company, place, country, years_active, notes, originated_by, status, updated_at)
VALUES (' Sélénia ', 'Lieu fictif', 'XX', '1817–1920', E'Essai, ligne 1\nligne 2', NULL, 0, '2001-01-01 00:00:00+00'),
       ('Ancienne Maison', NULL, NULL, NULL, NULL, 'llm', -1, now()),
       ('Récif', NULL, NULL, NULL, NULL, NULL, NULL, now());
INSERT INTO pianomodel SELECT id FROM manufacturer WHERE company = 'Sélénia';
INSERT INTO manufacturer_serial_numbers (manufacturer_id, serial_number, year, notes, kind)
SELECT id, 'FX-710000071', 2047, E'Historique, ligne 1\nligne 2', 1 FROM manufacturer WHERE company = 'Sélénia';
INSERT INTO manufacturer_serial_numbers (manufacturer_id, serial_number, year)
SELECT id, '710000093', 2049 FROM manufacturer WHERE company = 'Sélénia';
COMMIT;
