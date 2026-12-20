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
SELECT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261221_manufacturer_facts') AS appliquee \gset
\if :appliquee
LOCK TABLE manufacturer_fact IN ACCESS EXCLUSIVE MODE;
DO $guard$
BEGIN
    IF EXISTS (SELECT FROM manufacturer_fact) THEN
        RAISE EXCEPTION 'Lancer d’abord rollback_facts.sql et contrôler les faits restants';
    END IF;
END
$guard$;
DROP TABLE manufacturer_fact;
DELETE FROM pytune_schema_migrations WHERE id = '20261221_manufacturer_facts';
\else
\echo Migration absente, aucune modification.
\endif
COMMIT;
