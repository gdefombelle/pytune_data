"""Génération locale de scripts psql autonomes. Seuls les champs factuels sont projetés."""
import argparse
import json
from pathlib import Path
import re

from .ref_plan import BASIC, FULL

_CONFIRM = r"""\if :{?confirm}
\else
\set confirm non
\endif
SELECT :'confirm' = 'oui' AS confirme \gset
\if :confirme
\else
DO $$ BEGIN RAISE EXCEPTION 'Retour arrière refusé : utiliser -v confirm=oui'; END $$;
\endif
"""

# Les fiches enrichies ont, elles aussi, une source_key ref_2017. Seules les
# créations du lot doivent être retranchées du total de l'export initial.
_ORIGINAL = """NOT (originated_by IS NOT DISTINCT FROM 'ref_2017'
                      AND coalesce(source_key LIKE 'ref\\_2017:%' ESCAPE '\\', false))"""
_FIELDS = "company text, match_key text, is_white_label boolean, founded_year smallint, closed_year smallint, source_ref text, source_key text"


def _start(read_only=False, rollback=False):
    return r"""\set ON_ERROR_STOP on
""" + ("BEGIN READ ONLY;\n" if read_only else "BEGIN;\n") + r"""SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SET LOCAL standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \gset
""" + (_CONFIRM if rollback else "") + """
DO $pre$
BEGIN
    IF to_regclass('manufacturer') IS NULL OR to_regclass('pytune_schema_migrations') IS NULL THEN
        RAISE EXCEPTION 'Table manufacturer ou suivi des migrations absent';
    END IF;
    IF NOT EXISTS (SELECT FROM pytune_schema_migrations WHERE id = '20261220_manufacturer_sources')
       OR to_regclass('manufacturer_alias') IS NULL THEN
        RAISE EXCEPTION 'Appliquer et vérifier la migration 20261220_manufacturer_sources';
    END IF;
END
$pre$;
"""


def _digest(fields):
    if tuple(fields) not in (BASIC, FULL):
        raise ValueError("Colonnes de contrôle inconnues")
    pieces = [f"encode(convert_to(coalesce({key}::text, ''), 'UTF8'), 'hex')" for key in fields]
    joined = " || '|' || ".join(pieces)
    return f"(SELECT md5(coalesce(string_agg({joined}, E'\\n' ORDER BY id), '')) FROM manufacturer WHERE {_ORIGINAL})"


def _values(items, fields):
    keys = [field.split()[0] for field in fields.split(",")]
    rows = [{key: item[key] for key in keys} for item in items]
    data = json.dumps(rows, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    # Ni texte libre, ni séquences psql : une seule ligne dans le corps dollar-quoté.
    data = data.replace("'", "''").replace("$", r"\u0024")
    return f"jsonb_to_recordset('{data}'::jsonb) AS p({fields})"


def _import(plan):
    existing = plan["existing"]
    fingerprint = _digest(existing["columns"])
    all_fields = _digest(FULL)
    maximum = "NULL" if existing["max_id"] is None else str(int(existing["max_id"]))
    return _start() + f"""
LOCK TABLE manufacturer IN SHARE ROW EXCLUSIVE MODE;
DO $d01$
DECLARE
    n_insert integer;
    n_update integer;
    n_alias integer;
    n_link integer;
    avant text;
BEGIN
    IF (SELECT count(*) FROM manufacturer WHERE {_ORIGINAL}) <> {int(existing['count'])}
       OR (SELECT max(id) FROM manufacturer WHERE {_ORIGINAL}) IS DISTINCT FROM {maximum}
       OR {fingerprint} <> '{existing["md5"]}' THEN
        RAISE EXCEPTION 'La table a changé depuis l''export : régénérer le plan.';
    END IF;
    avant := {all_fields};

    UPDATE manufacturer AS m SET
        match_key = coalesce(m.match_key, p.match_key),
        founded_year = coalesce(m.founded_year, p.founded_year),
        closed_year = coalesce(m.closed_year, p.closed_year),
        source = coalesce(m.source, 'ref_2017'),
        source_ref = coalesce(m.source_ref, p.source_ref),
        source_key = coalesce(m.source_key, p.source_key)
    FROM {_values(plan['update'], 'id integer, ' + _FIELDS)}
    WHERE m.id = p.id AND (
        m.match_key IS NULL
        OR (m.founded_year IS NULL AND p.founded_year IS NOT NULL)
        OR (m.closed_year IS NULL AND p.closed_year IS NOT NULL)
        OR m.source IS NULL OR m.source_ref IS NULL OR m.source_key IS NULL);
    GET DIAGNOSTICS n_update = ROW_COUNT;

    INSERT INTO manufacturer (company, normalized_name, originated_by, status, permanently_closed,
        years_active, match_key, is_white_label, founded_year, closed_year, source, source_ref, source_key)
    SELECT p.company, p.company, 'ref_2017', 0, p.closed_year IS NOT NULL,
           CASE WHEN p.founded_year IS NOT NULL OR p.closed_year IS NOT NULL
                THEN concat(p.founded_year, '–', p.closed_year) END,
           p.match_key, p.is_white_label, p.founded_year, p.closed_year, 'ref_2017', p.source_ref, p.source_key
    FROM {_values(plan['insert'], _FIELDS)}
    WHERE NOT EXISTS (SELECT FROM manufacturer m WHERE m.source_key = p.source_key)
    ON CONFLICT (source_key) WHERE source_key IS NOT NULL DO NOTHING;
    GET DIAGNOSTICS n_insert = ROW_COUNT;

    UPDATE manufacturer AS m SET made_by_id = (SELECT t.id FROM manufacturer t WHERE t.source_key = p.target)
    FROM {_values(plan['made_by'], 'source_key text, target text')}
    WHERE m.source_key = p.source_key AND m.made_by_id IS NULL AND p.target <> p.source_key;
    GET DIAGNOSTICS n_link = ROW_COUNT;

    INSERT INTO manufacturer_alias (manufacturer_id, alias, match_key, kind, source)
    SELECT m.id, p.alias, p.match_key, p.kind, 'ref_2017'
    FROM {_values(plan['alias'], 'source_key text, alias text, match_key text, kind text')}
    JOIN manufacturer m ON m.source_key = p.source_key
    WHERE NOT EXISTS (SELECT FROM manufacturer_alias a
                      WHERE a.manufacturer_id = m.id AND a.match_key = p.match_key)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS n_alias = ROW_COUNT;

    IF avant IS DISTINCT FROM {all_fields} THEN
        RAISE EXCEPTION 'Une ancienne colonne a été modifiée, import annulé';
    END IF;
    IF (SELECT count(*) FROM manufacturer WHERE originated_by = 'ref_2017') <> {len(plan["insert"])}
       OR (SELECT count(*) FROM manufacturer WHERE source_key LIKE 'ref\\_2017:%' ESCAPE '\\')
           <> {len(plan["insert"]) + len(plan["update"])} THEN
        RAISE EXCEPTION 'Clés ref_2017 incompatibles avec le plan, import annulé';
    END IF;
    RAISE NOTICE 'Insérés %, mis à jour %, alias %, liens %', n_insert, n_update, n_alias, n_link;
END
$d01$;
COMMIT;
"""


def _rollback():
    return _start(rollback=True) + r"""
DO $pre$
BEGIN
    IF to_regclass('pianomodel') IS NULL OR to_regclass('piano_images') IS NULL
       OR to_regclass('manufacturer_serial_numbers') IS NULL THEN
        RAISE EXCEPTION 'Impossible de contrôler les références aux fabricants';
    END IF;
END
$pre$;
LOCK TABLE manufacturer, manufacturer_alias, pianomodel, piano_images, manufacturer_serial_numbers
    IN SHARE ROW EXCLUSIVE MODE;
DO $guard$
DECLARE
    ids text;
BEGIN
    SELECT string_agg(m.id::text, ', ' ORDER BY m.id) INTO ids
    FROM manufacturer m
    WHERE m.originated_by = 'ref_2017' AND (
        EXISTS (SELECT FROM pianomodel WHERE manufacturer_id = m.id)
        OR EXISTS (SELECT FROM piano_images WHERE manufacturer_id = m.id)
        OR EXISTS (SELECT FROM manufacturer_serial_numbers WHERE manufacturer_id = m.id)
        OR EXISTS (SELECT FROM manufacturer r WHERE r.made_by_id = m.id
                   AND r.originated_by IS DISTINCT FROM 'ref_2017'
                   AND NOT coalesce(r.source_key LIKE 'ref\_2017:%' ESCAPE '\', false))
        OR EXISTS (SELECT FROM manufacturer_alias a WHERE a.manufacturer_id = m.id
                   AND a.source IS DISTINCT FROM 'ref_2017'));
    IF ids IS NOT NULL THEN
        RAISE EXCEPTION 'Fabricants encore référencés, id : %', ids;
    END IF;
END
$guard$;
DELETE FROM manufacturer_alias WHERE source = 'ref_2017';
UPDATE manufacturer SET match_key = NULL, is_white_label = false, made_by_id = NULL,
    founded_year = NULL, closed_year = NULL, source = NULL, source_ref = NULL, source_key = NULL
WHERE originated_by IS DISTINCT FROM 'ref_2017' AND source_key LIKE 'ref\_2017:%' ESCAPE '\';
DELETE FROM manufacturer WHERE originated_by = 'ref_2017';
COMMIT;
"""


def _verify(plan):
    existing = plan["existing"]
    return _start(read_only=True) + f"""
SELECT controle, CASE WHEN valide THEN 'OK' ELSE 'ÉCHEC' END AS resultat
FROM (VALUES
    ('Fabricants insérés', (SELECT count(*) FROM manufacturer WHERE originated_by = 'ref_2017')
                           = {len(plan['insert'])}),
    ('Clés ref_2017', (SELECT count(*) FROM manufacturer WHERE source_key LIKE 'ref\\_2017:%' ESCAPE '\\')
                    = {len(plan['insert']) + len(plan['update'])}),
    ('Noms normalisés ref_2017', NOT EXISTS (
        SELECT FROM manufacturer WHERE source_key LIKE 'ref\\_2017:%' ESCAPE '\\'
        AND normalized_name IS DISTINCT FROM unaccent(company))),
    ('Alias ref_2017', (SELECT count(*) FROM manufacturer_alias WHERE source = 'ref_2017')
                     = {len(plan['alias'])}),
    ('Noms uniques', NOT EXISTS (SELECT FROM manufacturer WHERE originated_by = 'ref_2017'
                                GROUP BY company HAVING count(*) > 1)),
    ('Aucun auto-lien', NOT EXISTS (SELECT FROM manufacturer WHERE made_by_id = id)),
    ('Liens prévus', NOT EXISTS (
        SELECT FROM {_values(plan['made_by'], 'source_key text, target text')}
        LEFT JOIN manufacturer m ON m.source_key = p.source_key
        LEFT JOIN manufacturer t ON t.id = m.made_by_id
        WHERE t.source_key IS DISTINCT FROM p.target)),
    ('Empreinte {", ".join(existing["columns"])}', {_digest(existing["columns"])} = '{existing["md5"]}')
) AS tests(controle, valide);
ROLLBACK;
"""


def generate(plan: Path, out: Path):
    data = json.loads(plan.read_text(encoding="utf-8"))
    if not re.fullmatch("[0-9a-f]{32}", data["existing"]["md5"]):
        raise ValueError("Empreinte invalide")
    out.mkdir(parents=True, exist_ok=True)
    for name, body in (("import_ref_manufacturers", _import(data)),
                       ("rollback_ref_import", _rollback()), ("verify_ref_import", _verify(data))):
        (out / (name + ".sql")).write_text(body, encoding="utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--plan", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    generate(**vars(cli.parse_args()))
