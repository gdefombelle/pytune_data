-- D05 sur le schéma jetable après les migrations D01 à D04.
-- fixture_schema.sql a déjà installé pg_trgm et unaccent.
BEGIN;
ALTER TABLE pianomodel ADD COLUMN id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY;
CREATE TABLE pianomodel_user (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    manufacturer_id integer REFERENCES manufacturer(id),
    pianomodel_id integer REFERENCES pianomodel(id)
);
GRANT SELECT ON pianomodel, pianomodel_user TO pytune_readonly;

-- À score égal, les identifiants seuls donneraient le mauvais ordre.
INSERT INTO manufacturer (company, originated_by, place, country) VALUES
    ('Veloria A', 'ref_2017', NULL, NULL),
    ('Véloria A', NULL, 'Lieu fictif', 'XX'),
    ('Veloria B', 'ref_2017', NULL, NULL),
    ('Veloria C', 'ref_2017', 'Cité fictive', 'XX'),
    ('Veloria D', 'llm', NULL, NULL),
    ('Veloria E', 'prive@example.test', NULL, NULL),
    ('Veloria F', NULL, NULL, NULL),
    ('Veloria G', 'ref_2017', NULL, NULL),
    ('Sombriva', 'ref_2017', NULL, NULL),
    ('Sómbriva', 'prive@example.test', NULL, NULL),
    ('Célomire', 'ref_2017', NULL, NULL),
    ('Celomire', 'llm', NULL, NULL),
    ('Orphilia', 'llm', NULL, NULL);
INSERT INTO manufacturer_serial_numbers (manufacturer_id, serial_number)
SELECT id, 'FX-SERIE-FICTIVE' FROM manufacturer
WHERE company IN ('Veloria A', 'Veloria C', 'Veloria F');

-- Un doublon par nom et alias, un autre par alias seul.
INSERT INTO manufacturer_alias (manufacturer_id, alias, match_key, kind)
SELECT id, spelling, key, 'spelling' FROM manufacturer
CROSS JOIN (VALUES ('Célomire', 'celomire'), ('Orphília', 'orphilia')) a(spelling, key)
WHERE company = 'Veloria B';
INSERT INTO pianomodel (manufacturer_id)
SELECT id FROM manufacturer CROSS JOIN generate_series(1, 2) WHERE company = 'Celomire';
-- Lien direct seul, puis lien par modèle seul, puis les deux pour le même piano.
INSERT INTO pianomodel_user (manufacturer_id, pianomodel_id)
SELECT id, NULL FROM manufacturer WHERE company = 'Celomire'
UNION ALL
SELECT NULL, min(pm.id) FROM pianomodel pm JOIN manufacturer m ON m.id = pm.manufacturer_id
WHERE m.company = 'Celomire'
UNION ALL
SELECT m.id, min(pm.id) FROM pianomodel pm JOIN manufacturer m ON m.id = pm.manufacturer_id
WHERE m.company = 'Celomire' GROUP BY m.id;

-- Recherche chronométrée sur 8 000 fabricants, avec 100 paires homonymes.
INSERT INTO manufacturer (company, originated_by)
SELECT 'Solivane ' || n, origin
FROM generate_series(1, 100) n CROSS JOIN (VALUES ('ref_2017'), (NULL)) o(origin);
INSERT INTO manufacturer (company, originated_by)
SELECT 'Fictif ' || substr(md5(n::text), 1, 12), 'ref_2017'
FROM generate_series(1, 8000 - (SELECT count(*) FROM manufacturer)) n;
ANALYZE manufacturer;
ANALYZE manufacturer_serial_numbers;
COMMIT;
