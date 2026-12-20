"""Construit les trois scripts psql privés du lot D03 à partir du plan vérifié."""
import argparse
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path

from .ref_sql import _CONFIRM
from .serial_plan import CUTOFF, HISTORICAL, INPUTS, digest, prepare

_BATCH = ("manufacturer_id", "serial_number", "year", "source_ref", "source_key")
_OLD = "s.source IS DISTINCT FROM 'ref_2017'"
_TABLE = "manufacturer_serial_numbers s"
_WITH_OWNER = _TABLE + " LEFT JOIN manufacturer m ON m.id = s.manufacturer_id"
_LOCK = """LOCK TABLE manufacturer IN SHARE MODE;
LOCK TABLE manufacturer_serial_numbers IN SHARE ROW EXCLUSIVE MODE;
"""


def _start(readonly=False, rollback=False):
    return ("\\set ON_ERROR_STOP on\n\\set VERBOSITY terse\n"
            + ("BEGIN READ ONLY;\n" if readonly else "BEGIN;\n")
            + """SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SET LOCAL standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \\gset
"""
            + (_CONFIRM if rollback else "")
            + """
DO $pre$
BEGIN
    IF to_regclass('pytune_schema_migrations') IS NULL OR NOT EXISTS (
        SELECT FROM pytune_schema_migrations WHERE id = '20261222_serial_numbers_sources'
    ) THEN
        RAISE EXCEPTION 'Appliquer 20261222_serial_numbers_sources';
    END IF;
END
$pre$;
""")


def _sql_digest(fields, table, condition, order):
    expressions = []
    for field in fields:
        prefix = "m" if field == "source_key" else "s"
        expressions.append(f"encode(convert_to(coalesce({prefix}.{field}::text, ''), 'UTF8'), 'hex')")
    line = " || '|' || ".join(expressions)
    return (f"(SELECT md5(coalesce(string_agg({line}, E'\\n' ORDER BY {order}), '')) "
            f"FROM {table} WHERE {condition})")


def _historical(snapshot, *, check_targets=False):
    maximum = "NULL" if snapshot["max_id"] is None else str(snapshot["max_id"])
    targets = """
    IF EXISTS (
        SELECT FROM (SELECT DISTINCT manufacturer_id, source_key FROM d03) p
        LEFT JOIN manufacturer m ON m.id = p.manufacturer_id
        WHERE m.id IS NULL OR m.source_key IS DISTINCT FROM p.source_key OR EXISTS (
            SELECT FROM manufacturer_serial_numbers s
            WHERE s.manufacturer_id = p.manufacturer_id AND s.source IS DISTINCT FROM 'ref_2017'
        )
    ) THEN
        RAISE EXCEPTION 'Fabricant absent ou déjà numéroté';
    END IF;
""" if check_targets else ""
    return f"""
    IF (SELECT count(*) FROM {_TABLE} WHERE {_OLD}) <> {snapshot["count"]}
       OR (SELECT max(s.id) FROM {_TABLE} WHERE {_OLD}) IS DISTINCT FROM {maximum} THEN
        RAISE EXCEPTION 'La table des numéros a changé depuis l’export';
    END IF;
    {targets}
    IF {_sql_digest(HISTORICAL, _TABLE, _OLD, "s.id")} <> '{snapshot["md5"]}'
       OR EXISTS (SELECT FROM {_TABLE} WHERE {_OLD}
                  AND (s.source IS NOT NULL OR s.source_ref IS NOT NULL OR s.internal_only)) THEN
        RAISE EXCEPTION 'La table des numéros a changé depuis l’export';
    END IF;"""


def _check_batch(inserts):
    expected = digest(inserts, _BATCH)
    actual = _sql_digest(_BATCH, _WITH_OWNER, "s.source = 'ref_2017'", "s.manufacturer_id, s.year")
    return f"""
    IF (SELECT count(*) FROM manufacturer_serial_numbers WHERE source = 'ref_2017') <> {len(inserts)}
       OR {actual} <> '{expected}'
       OR EXISTS (
           SELECT FROM (
               SELECT s.*, lag(year) OVER w AS prev_year, lag(serial_number_int) OVER w AS prev_number
               FROM manufacturer_serial_numbers s WHERE source = 'ref_2017'
               WINDOW w AS (PARTITION BY manufacturer_id ORDER BY year, serial_number_int)
           ) b WHERE year IS NULL OR serial_number !~ '^[0-9]+$'
               OR internal_only IS DISTINCT FROM (year > {CUTOFF})
               OR serial_number_int IS DISTINCT FROM serial_number::integer
               OR notes IS NOT NULL OR kind IS DISTINCT FROM 0
               OR prev_year >= year OR prev_number >= serial_number_int
       ) OR EXISTS (
           SELECT FROM manufacturer_serial_numbers b JOIN manufacturer_serial_numbers s
               ON b.manufacturer_id = s.manufacturer_id
           WHERE b.source = 'ref_2017' AND {_OLD}
       ) THEN
        RAISE EXCEPTION 'Lot de numéros incohérent';
    END IF;"""


def _import(snapshot, inserts):
    # Seul l'import contient la charge utile. L'encodage évite de lister les
    # couples dans le script, sans remplacer la protection du fichier local.
    data = json.dumps(inserts, ensure_ascii=False, separators=(",", ":")).encode()
    payload = b64encode(data).decode("ascii")
    # Une seconde empreinte transactionnelle distingue aussi NULL de la chaîne vide.
    before = f"""(SELECT md5(coalesce(string_agg(to_jsonb(s)::text, E'\\n' ORDER BY id), ''))
        FROM {_TABLE} WHERE {_OLD})"""
    return _start() + _LOCK + f"""
CREATE TEMP TABLE d03 ON COMMIT DROP AS
SELECT * FROM jsonb_to_recordset(convert_from(decode('{payload}', 'base64'), 'UTF8')::jsonb)
    AS p(manufacturer_id integer, source_key text, year integer, serial_number text,
         source_ref text, internal_only boolean);
DO $import$
DECLARE
    avant text;
    ajouts integer;
BEGIN
    {_historical(snapshot, check_targets=True)}
    avant := {before};
    IF NOT EXISTS (SELECT FROM manufacturer_serial_numbers WHERE source = 'ref_2017') THEN
        INSERT INTO manufacturer_serial_numbers
            (manufacturer_id, serial_number, year, notes, kind, source, source_ref, internal_only)
        SELECT manufacturer_id, serial_number, year, NULL, 0, 'ref_2017', source_ref, internal_only
        FROM d03 ORDER BY manufacturer_id, year
        ON CONFLICT ON CONSTRAINT unique_manufacturer_serial_year DO NOTHING;
        GET DIAGNOSTICS ajouts = ROW_COUNT;
        IF ajouts <> {len(inserts)} THEN
            RAISE EXCEPTION 'Lot de numéros incohérent';
        END IF;
    END IF;
    {_check_batch(inserts)}
    IF avant IS DISTINCT FROM {before} THEN
        RAISE EXCEPTION 'Une ligne historique a changé';
    END IF;
END
$import$;
COMMIT;
"""


def _verify(snapshot, inserts):
    return _start(readonly=True) + f"""
DO $verify$
BEGIN
    {_historical(snapshot)}
    {_check_batch(inserts)}
END
$verify$;
SELECT coalesce(source, 'historique') AS provenance, count(*) AS lignes,
       count(DISTINCT manufacturer_id) AS fabricants, count(*) FILTER (WHERE internal_only) AS internes
FROM manufacturer_serial_numbers GROUP BY source ORDER BY source NULLS FIRST;
\\echo D03 empreinte et numéros OK
ROLLBACK;
"""


def _rollback(inserts):
    return _start(rollback=True) + _LOCK + f"""
DO $undo$
BEGIN
    IF NOT EXISTS (SELECT FROM manufacturer_serial_numbers WHERE source = 'ref_2017') THEN
        RETURN;
    END IF;
    {_check_batch(inserts)}
    DELETE FROM manufacturer_serial_numbers WHERE source = 'ref_2017';
    IF EXISTS (SELECT FROM manufacturer_serial_numbers WHERE source = 'ref_2017') THEN
        RAISE EXCEPTION 'Retour arrière incomplet';
    END IF;
END
$undo$;
COMMIT;
"""


def generate(plan: Path, out: Path):
    saved = json.loads(plan.read_text(encoding="utf-8"))
    files = saved["files"]
    inputs = {k: plan.parent / files[k]["path"] for k in INPUTS}
    for key, path in inputs.items():
        if sha256(path.read_bytes()).hexdigest() != files[key]["sha256"]:
            raise ValueError("Entrées modifiées depuis le plan D03")
    report, inserts, *_ = prepare(**inputs, current_year=saved["current_year"])
    if any(saved[k] != value for k, value in report.items()):
        raise ValueError("Plan D03 incohérent avec les entrées")
    snapshot = report["historique"]
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, script in (("import", _import(snapshot, inserts)), ("verify", _verify(snapshot, inserts)),
                         ("rollback", _rollback(inserts))):
        dest = out / f"{name}_serials.sql"
        temp = dest.with_suffix(".part")
        with temp.open("w", encoding="utf-8") as stream:
            temp.chmod(0o600)
            stream.write(script)
        temp.replace(dest)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--plan", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    generate(**vars(cli.parse_args()))
