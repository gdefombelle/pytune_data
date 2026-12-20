\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \gset
\if :{?confirm}
\else
\set confirm non
\endif
SELECT :'confirm' = 'oui' AS confirme \gset
\if :confirme
\else
DO $$ BEGIN RAISE EXCEPTION 'Retour arrière refusé : utiliser -v confirm=oui'; END $$;
\endif
LOCK TABLE manufacturer IN SHARE ROW EXCLUSIVE MODE;
SELECT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261223_manufacturer_merge') AS appliquee \gset
\if :appliquee
LOCK TABLE manufacturer_merge IN ACCESS EXCLUSIVE MODE;
DO $guard$
BEGIN
    IF EXISTS (SELECT FROM manufacturer_merge) THEN
        RAISE EXCEPTION 'Lancer d’abord rollback_merge.sql pour chaque lot de fusions restant';
    END IF;
END
$guard$;
DROP TABLE manufacturer_merge;
DELETE FROM pytune_schema_migrations WHERE id = '20261223_manufacturer_merge';
\else
\echo Migration absente, aucune modification.
\endif
COMMIT;
