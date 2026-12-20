\set ON_ERROR_STOP on
BEGIN READ ONLY;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT current_schema(), current_user, pg_get_userbyid(relowner) AS proprietaire, relacl
FROM pg_class WHERE oid = 'manufacturer'::regclass;
SELECT count(*) AS total, max(id) AS dernier_id,
       count(*) FILTER (WHERE nullif(place, '') IS NULL) AS lieux_vides,
       count(*) FILTER (WHERE nullif(country, '') IS NULL) AS pays_vides,
       count(*) FILTER (WHERE nullif(years_active, '') IS NULL) AS periodes_vides,
       count(*) FILTER (WHERE founded_year IS NULL) AS fondations_vides,
       count(*) FILTER (WHERE closed_year IS NULL) AS fermetures_vides,
       count(*) FILTER (WHERE permanently_closed IS NULL) AS etats_vides,
       count(*) FILTER (WHERE nullif(acquired_by, '') IS NULL) AS repreneurs_vides
FROM manufacturer;
SELECT id, applied_at FROM pytune_schema_migrations
WHERE id IN ('20261220_manufacturer_sources', '20261221_manufacturer_facts') ORDER BY id;
ROLLBACK;
