"""Prépare hors base les revues et l’import transactionnel des faits."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
from hashlib import md5
import json
from pathlib import Path

from .aps_extract import match_pages, validate_facts
from .aps_fetch import page_url
from .facts_notes import generated_notes, historical_notes, note_prefixes, parse_years_active
from .ref_facts import years_active
from .ref_sql import _CONFIRM, _values

FIELDS = dict(place="text", country="text", years_active="text", founded_year="smallint",
              closed_year="smallint", permanently_closed="boolean", acquired_by="text")
LIMITS = dict(place=120, country=50, years_active=50)
YEARS = ("founded_year", "closed_year")
_GUARDED = ("id", "company", *FIELDS, "wiki_url", "created_at", "originated_by", "status",
            "match_key", "is_white_label", "made_by_id", "source", "source_ref", "source_key")
_REQUIRED = (*_GUARDED, "notes", "updated_at", "normalized_name")
_COLUMNS = """manufacturer_id integer, field text, value text, source text,
    source_url text, confidence smallint, apply boolean"""
_PRIORITY = {"aps": 0, "ref_2017": 1, "notes": 2}


def _boolean(value):
    if value in ("t", "true", True):
        return "true"
    if value in ("f", "false", False):
        return "false"
    raise ValueError("Booléen CSV invalide")


def read_existing(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not set(_REQUIRED).issubset(reader.fieldnames or []):
            raise ValueError("Export complet de manufacturer après D01 requis")
        rows = sorted(reader, key=lambda row: int(row["id"]))
    ids = {int(row["id"]) for row in rows}
    keys = [row["source_key"] for row in rows if row["source_key"]]
    if len(ids) != len(rows) or len(keys) != len(set(keys)) or any(None in row.values() for row in rows):
        raise ValueError("Export incomplet ou identifiants en double")
    for row in rows:
        for field in ("permanently_closed", "is_white_label"):
            if row[field]:
                row[field] = _boolean(row[field])
        dt = datetime.fromisoformat(row["created_at"])
        if dt.tzinfo is None:
            raise ValueError("created_at sans fuseau dans l’export")
        row["created_at"] = dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")
    return rows


def _candidate(i, field, value, source, url):
    if field == "permanently_closed":
        value = _boolean(value)
    elif field in YEARS:
        if type(value) is not int or not 1600 <= value <= 2100:
            raise ValueError("Année de fait invalide")
    elif not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError("Valeur de fait invalide")
    return dict(manufacturer_id=i, field=field, value=str(value), source=source,
                source_url=url, confidence=85 if source == "aps" else 90, apply=False)


def _collect(rows, ref, pages):
    keys = {row["source_key"]: int(row["id"]) for row in rows if row["source_key"]}
    candidates = []
    for record in ref:
        i = keys.get(record["source_key"])
        if i is not None:
            for field, value in record["fields"].items():
                if field not in FIELDS:
                    raise ValueError("Champ inconnu dans les faits du référentiel")
                candidates.append(_candidate(i, field, value, "ref_2017", None))
    for page in pages:
        if page_url(page["url"]) != page["url"]:
            raise ValueError("URL APS invalide")
        page["facts"] = validate_facts(page["facts"])
    matched, review = match_pages(pages, rows)
    aliases = defaultdict(list)
    for i, page in matched:
        aliases[i].extend(page["facts"]["aliases"] or [])
        fields = {k: v for k, v in page["facts"].items() if v is not None and k != "aliases"}
        founded, closed = fields.get("founded_year"), fields.get("closed_year")
        if founded is not None or closed is not None:
            fields["years_active"] = years_active(founded, closed)
        if closed is not None:
            fields.setdefault("permanently_closed", True)
        candidates.extend(_candidate(i, k, v, "aps", page["url"]) for k, v in fields.items())
    return candidates, review, aliases


def _check_period(i, row, selected, closures, conflicts):
    proposed = selected.get("years_active")
    raw = proposed["value"] if proposed else row["years_active"]
    period = parse_years_active(raw)
    if not period:
        return

    def reject(field, other):
        fact = selected.pop(field)
        conflicts.append((i, field, "contredit_years_active", fact["source"],
                          f'{fact["value"]} / {other}'))

    def incompatible(field, value):
        if field == "founded_year":
            return period.start is not None and abs(int(value) - period.start) > 2
        if field == "closed_year":
            return period.open_ended or abs(int(value) - period.end) > 2
        return value == "true" and period.open_ended

    # Une période proposée ne peut pas contredire une valeur déjà renseignée.
    if proposed:
        for field in (*YEARS, "permanently_closed"):
            if row[field] and incompatible(field, row[field]):
                reject("years_active", f"{field}={row[field]}")
                return

    # Même si closed_year est déjà renseigné, contrôler l'année qui a fourni
    # le booléen de fermeture dans la source retenue.
    closed = row["closed_year"] or selected.get("closed_year", {}).get("value")
    flag = selected.get("permanently_closed")
    if flag and flag["value"] == "true":
        for year in closures:
            if year["source"] == flag["source"] and incompatible("closed_year", year["value"]):
                closed = year["value"]
                break
    bad_end = closed and incompatible("closed_year", closed)
    for field in (*YEARS, "permanently_closed"):
        fact = selected.get(field)
        if not fact:
            continue
        linked = field == "permanently_closed" and fact["value"] == "true" and bad_end
        if linked or incompatible(field, fact["value"]):
            reject(field, f"{raw} (closed_year={closed})" if linked else raw)
            # Deux propositions incompatibles restent toutes deux en revue.
            if "years_active" in selected:
                reject("years_active", f'{field}={fact["value"]}')


def _select(rows, candidates):
    by_id = {int(row["id"]): row for row in rows}
    by_field = defaultdict(list)
    unique = defaultdict(list)
    conflicts = []
    for fact in candidates:
        key = (fact["manufacturer_id"], fact["field"], fact["source"])
        unique[key].append(fact)
    for (i, field, source), facts in sorted(unique.items()):
        if len({item["value"] for item in facts}) > 1:
            conflicts.append((i, field, "source_en_desaccord", source,
                              " / ".join(sorted({item["value"] for item in facts}))))
            continue
        by_field[i, field].append(facts[0])

    blocked_years = set()
    selections = defaultdict(dict)
    for (i, field), facts in by_field.items():
        facts.sort(key=lambda f: _PRIORITY[f["source"]])
        winner = facts[0]
        if field in YEARS and len(facts) > 1 and abs(int(winner["value"]) - int(facts[1]["value"])) > 2:
            conflicts.append((i, field, "annees_en_desaccord", "aps / ref_2017",
                              f'{winner["value"]} / {facts[1]["value"]}'))
            blocked_years.add(i)
            continue
        for fact in facts:
            if field in LIMITS and len(fact["value"]) > LIMITS[field]:
                conflicts.append((i, field, "trop_long", fact["source"], str(len(fact["value"]))))
        if field in FIELDS and not by_id[i][field]:
            valid = next((f for f in facts if field not in LIMITS or len(f["value"]) <= LIMITS[field]), None)
            if valid:
                selections[i][field] = valid

    for i, row in by_id.items():
        selected = selections.get(i, {})
        if i in blocked_years:
            selected.pop("years_active", None)
        _check_period(i, row, selected, by_field.get((i, "closed_year"), ()), conflicts)
        dates = [row[field] or selected.get(field, {}).get("value") for field in YEARS]
        if all(dates) and int(dates[0]) > int(dates[1]):
            conflicts.append((i, "years_active", "ordre_des_annees", "", " / ".join(dates)))
            for field in (*YEARS, "years_active"):
                selected.pop(field, None)
        for fact in selected.values():
            fact["apply"] = True
    return [fact for facts in by_field.values() for fact in facts], conflicts


def _digest(rows):
    data = "\n".join("|".join(row[key].encode("utf-8").hex() for key in _GUARDED) for row in rows)
    return md5(data.encode("ascii")).hexdigest()


def _sql_digest():
    def value(key):
        if key == "created_at":
            return """to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US')"""
        return f"{key}::text"
    columns = " || '|' || ".join(f"encode(convert_to(coalesce({value(key)}, ''), 'UTF8'), 'hex')"
                                 for key in _GUARDED)
    return f"(SELECT md5(coalesce(string_agg({columns}, E'\\n' ORDER BY id), '')) FROM manufacturer)"


def _begin(readonly=False, rollback=False):
    return ("\\set ON_ERROR_STOP on\n" + ("BEGIN READ ONLY;\n" if readonly else "BEGIN;\n")
            + """SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SET LOCAL standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \\gset
"""
            + (_CONFIRM if rollback else "")
            + """
DO $pre$
BEGIN
    IF to_regclass('manufacturer_fact') IS NULL OR NOT EXISTS (
        SELECT FROM pytune_schema_migrations WHERE id = '20261221_manufacturer_facts'
    ) THEN
        RAISE EXCEPTION 'Appliquer 20261221_manufacturer_facts';
    END IF;
END
$pre$;
""")


def _snapshot(rows, facts):
    after = {int(row["id"]): row.copy() for row in rows}
    for fact in facts:
        if fact["apply"] and fact["field"] in FIELDS:
            after[fact["manufacturer_id"]][fact["field"]] = fact["value"]
    return _digest(rows), _digest(after.values())


_JOIN = "f.manufacturer_id = p.manufacturer_id AND f.field = p.field AND f.source = p.source"
_DIFFERENT = "(f.value, f.source_url, f.confidence) IS DISTINCT FROM (p.value, p.source_url, p.confidence)"
_LOCK = "LOCK TABLE manufacturer, manufacturer_fact IN SHARE ROW EXCLUSIVE MODE;\n"
_BREAK = "(chr(10) || chr(10))"
_PRESENT_NOTE = f"strpos({_BREAK} || coalesce(m.notes, '') || {_BREAK}, {_BREAK} || p.value || {_BREAK}) > 0"
_NOTE_FIELDS = "id integer, size integer, digest text"


def _records(facts):
    return ("CREATE TEMP TABLE d02 ON COMMIT DROP AS SELECT * FROM "
            + _values(facts, _COLUMNS) + ";\n")


def _note_guard(prefixes):
    return f"""IF EXISTS (SELECT FROM {prefixes} JOIN manufacturer m ON m.id = p.id
        WHERE md5(left(coalesce(m.notes, ''), p.size)) <> p.digest) THEN
        RAISE EXCEPTION 'Le préfixe d’une note historique a changé';
    END IF;"""


def _count_guard(rows):
    maximum = str(int(rows[-1]["id"])) if rows else "NULL"
    return f"""IF (SELECT count(*) FROM manufacturer) <> {len(rows)}
       OR (SELECT max(id) FROM manufacturer) IS DISTINCT FROM {maximum} THEN
        RAISE EXCEPTION 'La table a changé depuis l’export';
    END IF;"""


def _apply():
    columns = ",\n        ".join(
        f"max(value) FILTER (WHERE field = '{field}')::{sql_type} AS {field}"
        for field, sql_type in FIELDS.items()
    )
    assignments = ",\n        ".join(
        f"{field} = CASE WHEN p.{field} IS NOT NULL AND "
        f"{'nullif(m.' + field + ", '')" if field in LIMITS or field == 'acquired_by' else 'm.' + field} IS NULL"
        f" THEN p.{field} ELSE m.{field} END" for field in FIELDS
    )
    return f"""
    WITH p AS (
        SELECT manufacturer_id,
        {columns}
        FROM d02 WHERE apply AND field <> 'notes' GROUP BY manufacturer_id
    )
    UPDATE manufacturer AS m SET
        {assignments}
    FROM p WHERE m.id = p.manufacturer_id;
    UPDATE manufacturer_fact f SET applied = true FROM d02 p
        WHERE {_JOIN} AND p.apply AND p.field <> 'notes';

    WITH appended AS (
        UPDATE manufacturer m
        SET notes = CASE WHEN coalesce(m.notes, '') = '' THEN p.value
                         ELSE m.notes || {_BREAK} || p.value END
        FROM d02 p JOIN manufacturer_fact f ON {_JOIN}
        WHERE p.field = 'notes' AND p.apply AND NOT f.applied
          AND m.id = p.manufacturer_id AND NOT ({_PRESENT_NOTE})
        RETURNING m.id
    )
    UPDATE manufacturer_fact f SET applied = true FROM appended
    WHERE f.manufacturer_id = appended.id AND f.field = 'notes' AND f.source = 'generated';
"""


def _ledger_check(source):
    return f"""NOT EXISTS (SELECT FROM {source}
        LEFT JOIN manufacturer_fact f ON {_JOIN}
        JOIN manufacturer m ON m.id = p.manufacturer_id
        WHERE f.id IS NULL OR {_DIFFERENT} OR (p.apply AND NOT f.applied)
           OR (p.field = 'notes' AND NOT ({_PRESENT_NOTE})))"""


def _import(rows, facts):
    before, after = _snapshot(rows, facts)
    return _begin() + _LOCK + _records(facts) + f"""
CREATE TEMP TABLE d02_prefixes ON COMMIT DROP AS SELECT * FROM {_values(note_prefixes(rows), _NOTE_FIELDS)};
DO $d02$
DECLARE empreinte text := {_sql_digest()};
BEGIN
    {_count_guard(rows)}
    {_note_guard("d02_prefixes p")}
    IF empreinte = '{after}' AND {_ledger_check('d02 p')} THEN
        RAISE NOTICE 'Lot déjà appliqué';
        RETURN;
    END IF;
    IF empreinte <> '{before}' THEN
        RAISE EXCEPTION 'Les valeurs ont changé depuis l’export';
    END IF;
    IF EXISTS (SELECT FROM d02 p JOIN manufacturer_fact f ON {_JOIN} WHERE {_DIFFERENT}) THEN
        RAISE EXCEPTION 'Un fait différent existe déjà pour cette provenance';
    END IF;
    INSERT INTO manufacturer_fact (manufacturer_id, field, value, source, source_url, confidence)
    SELECT manufacturer_id, field, value, source, source_url, confidence FROM d02 p
    WHERE NOT EXISTS (SELECT FROM manufacturer_fact f WHERE {_JOIN})
    ON CONFLICT (manufacturer_id, field, source) DO NOTHING;
    {_apply()}
    {_note_guard("d02_prefixes p")}
    IF {_sql_digest()} <> '{after}' OR NOT {_ledger_check('d02 p')} THEN
        RAISE EXCEPTION 'Empreinte ou compte de faits incorrect, import annulé';
    END IF;
END
$d02$;
COMMIT;
"""


def _verify(rows, facts):
    _, after = _snapshot(rows, facts)
    return _begin(readonly=True) + f"""
DO $d02$
BEGIN
    {_count_guard(rows)}
    {_note_guard(_values(note_prefixes(rows), _NOTE_FIELDS))}
    IF {_sql_digest()} <> '{after}' OR NOT {_ledger_check(_values(facts, _COLUMNS))} THEN
        RAISE EXCEPTION 'Empreinte ou compte de faits incorrect';
    END IF;
END
$d02$;
\\echo D02 empreinte et faits OK
ROLLBACK;
"""


def _rollback(facts):
    updates = "\n".join(
        f"""    UPDATE manufacturer m SET {field} = NULL
    FROM d02 p JOIN manufacturer_fact f ON {_JOIN}
    WHERE m.id = p.manufacturer_id AND p.field = '{field}' AND p.apply AND f.applied;"""
        for field in FIELDS
    )
    return _begin(rollback=True) + _LOCK + _records(facts) + f"""
DO $d02$
DECLARE notes_modifiees text;
BEGIN
    IF EXISTS (
        SELECT FROM d02 p JOIN manufacturer_fact f ON {_JOIN}
        JOIN manufacturer m ON m.id = p.manufacturer_id
        WHERE {_DIFFERENT} OR (p.field <> 'notes' AND p.apply AND f.applied
                              AND to_jsonb(m)->>p.field IS DISTINCT FROM f.value)
    ) THEN
        RAISE EXCEPTION 'Un fait ou un champ appliqué a changé depuis l’import';
    END IF;
{updates}
    WITH retired AS (
        UPDATE manufacturer m SET notes = CASE WHEN m.notes = f.value THEN NULL
            ELSE nullif(left(m.notes, length(m.notes) - length(f.value) - 2), '') END
        FROM d02 p JOIN manufacturer_fact f ON {_JOIN}
        WHERE m.id = f.manufacturer_id AND p.field = 'notes' AND p.apply AND f.applied
          AND (m.notes = f.value OR right(m.notes, length(f.value) + 2) = {_BREAK} || f.value)
        RETURNING m.id
    )
    UPDATE manufacturer_fact f SET applied = false FROM retired
    WHERE f.manufacturer_id = retired.id AND f.field = 'notes' AND f.source = 'generated';
    SELECT string_agg(f.manufacturer_id::text, ', ' ORDER BY f.manufacturer_id) INTO notes_modifiees
    FROM d02 p JOIN manufacturer_fact f ON {_JOIN} WHERE p.field = 'notes' AND p.apply AND f.applied;
    IF notes_modifiees IS NOT NULL THEN
        RAISE NOTICE 'Notes modifiées, conservées sur les fiches %', notes_modifiees;
    END IF;
    DELETE FROM manufacturer_fact f USING d02 p WHERE {_JOIN}
        AND (NOT f.applied OR (p.apply AND p.field <> 'notes'));
END
$d02$;
COMMIT;
"""


def generate(existing: Path, ref: Path, aps: Path | None, out: Path, *, estimate=False, aliases=None):
    rows = read_existing(existing)
    ref_facts = json.loads(ref.read_text(encoding="utf-8"))
    pages = json.loads(aps.read_text(encoding="utf-8"))["pages"] if aps else []
    candidates, review, by_alias = _collect(rows, ref_facts, pages)
    if aliases:
        with aliases.open(encoding="utf-8-sig", newline="") as stream:
            for alias in csv.DictReader(stream):
                by_alias[int(alias["manufacturer_id"])].append(alias["alias"])
    owner_facts, notes_review = historical_notes(rows)
    facts, conflicts = _select(rows, candidates + owner_facts)
    added = generated_notes(rows, facts, by_alias)
    facts.extend(added)
    origin = {int(row["id"]): ("crees" if row["originated_by"] == "ref_2017" else "historiques") for row in rows}
    counts = {kind: Counter(f["field"] for f in facts if f["apply"] and origin[f["manufacturer_id"]] == kind)
              for kind in ("historiques", "crees")}
    report = dict(faits=len(facts), applications=counts, revue_aps=len(review), conflits=len(conflicts),
                  faits_repreneur_notes=sum(f["source"] == "notes" for f in facts),
                  repreneurs_notes_appliques=sum(f["source"] == "notes" and f["apply"] for f in facts),
                  revue_notes=len(notes_review))
    out.mkdir(parents=True, exist_ok=True)
    for name, headings, data in (
        ("review_aps", ("name", "url", "motif", "manufacturer_ids"), review),
        ("review_conflicts", ("manufacturer_id", "field", "motif", "source", "valeurs"), conflicts),
        ("review_notes", ("manufacturer_id", "motif"), notes_review),
    ):
        with (out / f"{name}.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(headings)
            writer.writerows(data)
    (out / "facts_plan_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (out / "generated_notes.json").write_text(json.dumps(added, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not estimate:
        for name, sql in (("import", _import(rows, facts)), ("verify", _verify(rows, facts)),
                          ("rollback", _rollback(facts))):
            (out / f"{name}_facts.sql").write_text(sql, encoding="utf-8")
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("existing", "ref", "out", "aps"):
        cli.add_argument(f"--{key}", type=Path, required=key != "aps")
    cli.add_argument("--estimate", action="store_true", help="Revues et comptes, sans SQL")
    cli.add_argument("--aliases", type=Path, help="CSV facultatif manufacturer_id,alias")
    print(json.dumps(generate(**vars(cli.parse_args()))))
