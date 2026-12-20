"""D04. Génère une transaction réversible pour les seules décisions explicites."""
import argparse
from collections import defaultdict
import csv
from hashlib import md5, sha256
import json
from pathlib import Path

from .facts_notes import parse_years_active
from .merge_candidates import FIELDS, SOURCE, candidate_name, read_exports
from .normalize import match_key
from .ref_sql import _CONFIRM, _values

_PAIR = """position integer, dup_id integer, hist_id integer, dup_company text, hist_company text,
    spelling text, bounds text, allow_start boolean, allow_end boolean, archive boolean,
    serials integer, old_serials integer, aliases integer, facts integer, links integer,
    kept_aliases integer, kept_facts integer, add_name boolean"""
_DATE_FIELDS = ("years_active", "founded_year", "closed_year")
_TABLES = ("manufacturer_serial_numbers", "manufacturer_alias", "manufacturer_fact")


def decisions(path):
    selected = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise ValueError("En-tête de fusion_candidates.csv invalide")
        for row in reader:
            if None in row or None in row.values() or row["decision"] not in ("", "non", "fusion"):
                raise ValueError("Décision invalide ou ligne incomplète")
            if row["decision"] != "fusion":
                continue
            dup = int(row["dup_id"])
            if dup in selected:
                raise ValueError("Plusieurs décisions de fusion pour le même doublon")
            selected[dup] = row
    if not selected:
        raise ValueError("Aucune décision fusion, aucun SQL généré")
    return selected


def _years(hist, dup):
    """Les dates existantes restent prioritaires, y compris entre deux fusions."""
    period = parse_years_active(hist["years_active"])
    start, end = dup["founded_year"], dup["closed_year"]
    if hist["founded_year"] or (start and period and period.start and abs(int(start) - period.start) > 2):
        start = ""
    if hist["closed_year"] or (end and period and (period.open_ended or abs(int(end) - period.end) > 2)):
        end = ""
    first, last = hist["founded_year"] or start, hist["closed_year"] or end
    if first and last and int(first) > int(last):
        return False, False
    return bool(start), bool(end)


def _bounds(dup, hist):
    raw = "|".join(row[k].encode().hex() for row in (dup, hist) for k in _DATE_FIELDS)
    return md5(raw.encode("ascii")).hexdigest()


def _index(rows, fields):
    groups = defaultdict(set)
    for row in rows:
        groups[int(row["manufacturer_id"])].add(tuple(row[k] for k in fields))
    return groups


def plan_pairs(selected, manufacturers, aliases, serials, facts):
    by_id = {int(r["id"]): r for r in manufacturers}
    target_rows = {}
    numbers = _index(serials, ("id",))
    keys = _index(aliases, ("match_key",))
    fields = _index(facts, ("field", "source"))
    links = defaultdict(list)
    for i, row in by_id.items():
        if row["made_by_id"]:
            links[int(row["made_by_id"])].append(i)
    for row in serials:
        if int(row["manufacturer_id"]) in selected and row.get("source") != SOURCE:
            raise ValueError("Un numéro historique appartient à un doublon")
    pairs, scope = [], set()
    for pos, (d, row) in enumerate(selected.items()):
        h = int(row["hist_id"])
        dup, hist = by_id.get(d), by_id.get(h)
        if (not dup or not hist or dup["originated_by"] != SOURCE or hist["originated_by"] == SOURCE
                or candidate_name(dup["company"]) != row["dup_company"]
                or candidate_name(hist["company"]) != row["hist_company"]):
            raise ValueError("Fabricant, origine ou nom incompatible avec la décision")
        spelling = match_key(dup["company"])
        if not spelling or len(spelling) > 120:
            raise ValueError("Clé d’alias invalide")
        target = target_rows.setdefault(h, hist.copy())
        start, end = _years(target, dup)
        if start:
            target["founded_year"] = dup["founded_year"]
        if end:
            target["closed_year"] = dup["closed_year"]

        # Une seconde série ne peut pas être mélangée à une première série déplacée.
        archive = bool(numbers[h])
        kept_aliases = len(keys[d] - keys[h])
        kept_facts = len(fields[d] - fields[h])
        keys[h].update(keys[d])
        fields[h].update(fields[d])
        add_name = (spelling,) not in keys[h]
        keys[h].add((spelling,))
        pairs.append(dict(position=pos, dup_id=d, hist_id=h, dup_company=dup["company"],
                          hist_company=hist["company"], spelling=spelling, bounds=_bounds(dup, hist),
                          allow_start=start, allow_end=end, archive=archive,
                          serials=len(numbers[d]), old_serials=len(numbers[h]), aliases=len(keys[d]),
                          facts=len(fields[d]), links=len(links[d]), kept_aliases=kept_aliases,
                          kept_facts=kept_facts, add_name=add_name))
        if not archive:
            numbers[h].update(numbers[d])
        scope.update((d, h, *links[d]))
    return pairs, sorted(scope)


def _begin(verify=False, rollback=False):
    return ("\\set ON_ERROR_STOP on\n\\set VERBOSITY terse\n"
            + ("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\n" if verify else "BEGIN;\n")
            + """SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SET LOCAL standard_conforming_strings = on;
SET LOCAL TIME ZONE 'UTC';
SET LOCAL DateStyle = 'ISO, YMD';
SELECT pg_catalog.set_config('search_path', format('%I, pg_temp', current_schema()), true) AS chemin \\gset
"""
            + (_CONFIRM if rollback else "")
            + """
DO $pre$
BEGIN
    IF to_regclass('manufacturer_merge') IS NULL OR NOT EXISTS (
        SELECT FROM pytune_schema_migrations WHERE id = '20261223_manufacturer_merge'
    ) THEN
        RAISE EXCEPTION 'Appliquer 20261223_manufacturer_merge';
    END IF;
END
$pre$;
"""
            + ("" if verify else """
LOCK TABLE manufacturer IN ACCESS EXCLUSIVE MODE;
LOCK TABLE manufacturer_merge, manufacturer_serial_numbers, manufacturer_alias,
           manufacturer_fact, pianomodel, piano_images IN SHARE ROW EXCLUSIVE MODE;
"""))


def _hash(table, condition, expr="to_jsonb(t)"):
    return (f"(SELECT md5(coalesce(string_agg(({expr})::text, E'\\n' ORDER BY t.id), '')) "
            f"FROM {table} t WHERE {condition})")


def _state():
    hashes = [_hash("manufacturer", "t.id = ANY(scope)")]
    hashes.extend(_hash(table, "t.manufacturer_id = ANY(owners)") for table in _TABLES)
    return "jsonb_build_array(\n        " + ",\n        ".join(hashes) + ")"


def _protected():
    hist = _hash("manufacturer", "t.id = ANY(targets)",
                 "to_jsonb(t) - ARRAY['founded_year','closed_year','is_white_label','made_by_id']")
    serials = _hash("manufacturer_serial_numbers", "t.id = ANY(protected_ids)")
    return f"jsonb_build_array({hist},\n        {serials})"


def _orphans():
    checks = [
        f"EXISTS (SELECT FROM {table} t LEFT JOIN manufacturer m ON m.id=t.{column} "
        f"WHERE t.{column} IS NOT NULL AND m.id IS NULL)"
        for table, column in [(t, "manufacturer_id") for t in (*_TABLES, "pianomodel", "piano_images")]
        + [("manufacturer", "made_by_id")]
    ]
    return " OR\n       ".join(checks)


def _declarations(pairs, scope):
    batch = sha256(json.dumps(pairs, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    dups = [p["dup_id"] for p in pairs]
    targets = sorted({p["hist_id"] for p in pairs})
    return f"""
DO $d04$
DECLARE
    lot constant text := '{batch}';
    dups constant integer[] := ARRAY{dups};
    targets constant integer[] := ARRAY{targets};
    owners constant integer[] := dups || targets;
    scope constant integer[] := ARRAY{scope};
    protected_ids integer[];
    initial_state jsonb;
    protected_state jsonb;
    item record;
    n integer;
    added integer;
BEGIN
"""


# Un UPDATE ordinaire change updated_at et peut normaliser une valeur historique.
# La suspension est transactionnelle, limitée aux déclencheurs de maintenance
# connus, sous verrou exclusif. Les contraintes et les autres triggers restent actifs.
_PAUSE = """
    CREATE TEMP TABLE d04_triggers ON COMMIT DROP AS
        SELECT tgname, tgenabled FROM pg_trigger
        WHERE tgrelid = 'manufacturer'::regclass AND NOT tgisinternal AND tgenabled IN ('O','A')
          AND tgname IN ('set_updated_at','before_insert_or_update_manufacturer',
                         'trim_trailing_spaces_manufacturer_trigger');
    FOR item IN SELECT * FROM d04_triggers LOOP
        EXECUTE format('ALTER TABLE manufacturer DISABLE TRIGGER %I', item.tgname);
    END LOOP;
"""
_RESUME = """
    FOR item IN SELECT * FROM d04_triggers LOOP
        EXECUTE format('ALTER TABLE manufacturer ENABLE %s TRIGGER %I',
                       CASE WHEN item.tgenabled = 'A' THEN 'ALWAYS' ELSE '' END, item.tgname);
    END LOOP;
"""
_END = """
END
$d04$;
"""


def _verify_lot(pairs):
    return f"""
    IF EXISTS (
        SELECT FROM {_values(pairs, _PAIR)}
        LEFT JOIN manufacturer_merge j ON j.dup_id = p.dup_id
        LEFT JOIN manufacturer h ON h.id = p.hist_id
        WHERE j.hist_id IS DISTINCT FROM p.hist_id OR j.dup_row->>'company' IS DISTINCT FROM p.dup_company
           OR h.company IS DISTINCT FROM p.hist_company OR h.originated_by = 'ref_2017'
    ) OR EXISTS (SELECT FROM manufacturer WHERE id = ANY(dups)) OR
       {_orphans()} THEN
        RAISE EXCEPTION 'Fusion absente ou référence orpheline';
    END IF;
    IF EXISTS (
        SELECT FROM manufacturer_merge j WHERE j.dup_id = ANY(dups)
        AND ((j.moved->>'lot' = lot AND j.moved->'after' IS DISTINCT FROM {_state()})
             OR j.moved->>'seal' IS DISTINCT FROM md5(j.dup_row::text || (j.moved - 'seal')::text))
    ) THEN
        RAISE EXCEPTION 'État modifié depuis la fusion';
    END IF;
"""


def _check_inputs():
    dates = " || '|' || ".join(
        f"encode(convert_to(coalesce({r}.{k}::text, ''), 'UTF8'), 'hex')"
        for r in ("d", "h") for k in _DATE_FIELDS)
    return f"""
    IF EXISTS (
        SELECT FROM d04_pairs a
        LEFT JOIN manufacturer d ON d.id = a.dup_id
        LEFT JOIN manufacturer h ON h.id = a.hist_id
        WHERE d.originated_by IS DISTINCT FROM 'ref_2017' OR d.company IS DISTINCT FROM a.dup_company
           OR h.company IS DISTINCT FROM a.hist_company OR h.originated_by = 'ref_2017'
           OR md5({dates}) <> a.bounds
           OR (SELECT count(*) FROM manufacturer_serial_numbers WHERE manufacturer_id=a.dup_id) <> a.serials
           OR (SELECT count(*) FROM manufacturer_alias WHERE manufacturer_id=a.dup_id) <> a.aliases
           OR (SELECT count(*) FROM manufacturer_fact WHERE manufacturer_id=a.dup_id) <> a.facts
           OR (SELECT count(*) FROM manufacturer WHERE made_by_id=a.dup_id) <> a.links
    ) OR EXISTS (
        SELECT FROM manufacturer_serial_numbers s JOIN d04_pairs a ON a.dup_id = s.manufacturer_id
        WHERE to_jsonb(s)->>'source' IS DISTINCT FROM 'ref_2017'
    ) OR EXISTS (
        SELECT FROM manufacturer m JOIN d04_pairs a ON a.dup_id=m.made_by_id WHERE NOT (m.id = ANY(scope))
    ) THEN
        RAISE EXCEPTION 'Les fabricants ou les comptes diffèrent du plan';
    END IF;
    IF EXISTS (SELECT FROM pianomodel m JOIN d04_pairs a ON a.dup_id=m.manufacturer_id)
       OR EXISTS (SELECT FROM piano_images m JOIN d04_pairs a ON a.dup_id=m.manufacturer_id) THEN
        RAISE EXCEPTION 'Référence au doublon';
    END IF;
"""


def _archive():
    return f"""
    SELECT ARRAY(SELECT id FROM manufacturer_serial_numbers WHERE manufacturer_id=ANY(targets))
        INTO protected_ids;
    initial_state := {_state()};
    protected_state := {_protected()};
    INSERT INTO manufacturer_merge (dup_id, hist_id, dup_row, moved)
    SELECT a.dup_id, a.hist_id, to_jsonb(d), jsonb_build_object(
        'lot', lot, 'before', initial_state,
        'hist', jsonb_build_object('founded_year', h.founded_year, 'closed_year', h.closed_year,
                                  'made_by_id', h.made_by_id, 'is_white_label', h.is_white_label),
        'links', ARRAY(SELECT id FROM manufacturer WHERE made_by_id=d.id ORDER BY id),
        'serial_ids', ARRAY(SELECT id FROM manufacturer_serial_numbers WHERE manufacturer_id=d.id ORDER BY id),
        'archived', a.archive,
        'serials', CASE WHEN a.archive THEN ARRAY(SELECT to_jsonb(s) FROM manufacturer_serial_numbers s
                                                    WHERE s.manufacturer_id=d.id ORDER BY s.id) END,
        'aliases', ARRAY(SELECT to_jsonb(b) FROM manufacturer_alias b WHERE b.manufacturer_id=d.id ORDER BY b.id),
        'facts', ARRAY(SELECT to_jsonb(f) FROM manufacturer_fact f WHERE f.manufacturer_id=d.id ORDER BY f.id))
    FROM d04_pairs a JOIN manufacturer d ON d.id=a.dup_id JOIN manufacturer h ON h.id=a.hist_id;
"""


_MOVE = """
    FOR item IN SELECT a.*, j.moved FROM d04_pairs a JOIN manufacturer_merge j USING (dup_id, hist_id)
                ORDER BY a.position LOOP
        IF (SELECT count(*) FROM manufacturer_serial_numbers WHERE manufacturer_id=item.hist_id)
            <> item.old_serials THEN
            RAISE EXCEPTION 'Les numéros de la cible diffèrent du plan';
        END IF;
        IF item.archive THEN
            DELETE FROM manufacturer_serial_numbers WHERE manufacturer_id=item.dup_id;
        ELSE
            UPDATE manufacturer_serial_numbers SET manufacturer_id=item.hist_id
            WHERE manufacturer_id=item.dup_id;
        END IF;
        GET DIAGNOSTICS n = ROW_COUNT;
        IF n <> item.serials THEN RAISE EXCEPTION 'Compte de numéros incorrect'; END IF;

        DELETE FROM manufacturer_alias WHERE manufacturer_id=item.dup_id;
        INSERT INTO manufacturer_alias (id, manufacturer_id, alias, match_key, kind, source, created_at)
            OVERRIDING SYSTEM VALUE
        SELECT id, item.hist_id, alias, match_key, kind, source, created_at
        FROM jsonb_populate_recordset(NULL::manufacturer_alias, item.moved->'aliases')
        ON CONFLICT (manufacturer_id, match_key) DO NOTHING;
        GET DIAGNOSTICS n = ROW_COUNT;
        IF n <> item.kept_aliases THEN RAISE EXCEPTION 'Compte d’alias incorrect'; END IF;
        INSERT INTO manufacturer_alias (manufacturer_id, alias, match_key, kind, source)
        VALUES (item.hist_id, item.dup_company, item.spelling, 'spelling', 'ref_2017')
        ON CONFLICT (manufacturer_id, match_key) DO NOTHING RETURNING id INTO added;
        IF (added IS NOT NULL) <> item.add_name THEN RAISE EXCEPTION 'Alias inattendu'; END IF;
        UPDATE manufacturer_merge SET moved = moved || jsonb_build_object('added_alias', added)
        WHERE dup_id=item.dup_id;

        DELETE FROM manufacturer_fact WHERE manufacturer_id=item.dup_id;
        INSERT INTO manufacturer_fact (id, manufacturer_id, field, value, source, source_url,
                                       confidence, applied, created_at) OVERRIDING SYSTEM VALUE
        SELECT id, item.hist_id, field, value, source, source_url, confidence, false, created_at
        FROM jsonb_populate_recordset(NULL::manufacturer_fact, item.moved->'facts')
        ON CONFLICT (manufacturer_id, field, source) DO NOTHING;
        GET DIAGNOSTICS n = ROW_COUNT;
        IF n <> item.kept_facts THEN RAISE EXCEPTION 'Compte de faits incorrect'; END IF;

        UPDATE manufacturer h SET
            founded_year = coalesce(h.founded_year, CASE WHEN item.allow_start THEN d.founded_year END),
            closed_year = coalesce(h.closed_year, CASE WHEN item.allow_end THEN d.closed_year END),
            is_white_label = coalesce(h.is_white_label, d.is_white_label),
            made_by_id = coalesce(h.made_by_id, nullif(d.made_by_id, h.id))
        FROM manufacturer d WHERE d.id=item.dup_id AND h.id=item.hist_id;
    END LOOP;

    -- Traiter aussi les liens entre doublons du lot et les auto-liens induits.
    UPDATE manufacturer m SET made_by_id=nullif(a.hist_id, m.id)
    FROM d04_pairs a WHERE m.made_by_id=a.dup_id;
    IF EXISTS (SELECT FROM manufacturer m JOIN d04_pairs a ON a.dup_id=m.made_by_id)
       OR EXISTS (SELECT FROM manufacturer_alias m JOIN d04_pairs a ON a.dup_id=m.manufacturer_id)
       OR EXISTS (SELECT FROM manufacturer_fact m JOIN d04_pairs a ON a.dup_id=m.manufacturer_id)
       OR EXISTS (SELECT FROM manufacturer_serial_numbers m JOIN d04_pairs a ON a.dup_id=m.manufacturer_id)
       OR EXISTS (SELECT FROM pianomodel m JOIN d04_pairs a ON a.dup_id=m.manufacturer_id)
       OR EXISTS (SELECT FROM piano_images m JOIN d04_pairs a ON a.dup_id=m.manufacturer_id) THEN
        RAISE EXCEPTION 'Référence au doublon';
    END IF;
    DELETE FROM manufacturer d USING d04_pairs a WHERE d.id=a.dup_id;
    GET DIAGNOSTICS n = ROW_COUNT;
    IF n <> (SELECT count(*) FROM d04_pairs) THEN RAISE EXCEPTION 'Compte de fusions incorrect'; END IF;
"""


def _expected_counts(pairs, exports):
    """Comptes finaux sur les propriétaires du lot, sans bloquer une écriture sans rapport."""
    manufacturers, aliases, serials, facts = exports
    owners = {p[key] for p in pairs for key in ("dup_id", "hist_id")}
    counts = [sum(int(r["id"]) in owners for r in manufacturers) - len(pairs)]
    for rows in (serials, aliases, facts):
        counts.append(sum(int(r["manufacturer_id"]) in owners for r in rows))
    for p in pairs:
        counts[1] -= p["serials"] if p["archive"] else 0
        counts[2] += p["kept_aliases"] + int(p["add_name"]) - p["aliases"]
        counts[3] += p["kept_facts"] - p["facts"]
    return counts


def _check_counts(expected, before=False):
    # En cas de reprise, les paires déjà réalisées ne font plus partie du delta.
    remaining = ("count(*)", "sum(serials) FILTER (WHERE archive)",
                 "sum(aliases - kept_aliases - add_name::int)", "sum(facts - kept_facts)")
    checks = []
    for table, count, delta in zip(("manufacturer", *_TABLES), expected, remaining):
        key = "id" if table == "manufacturer" else "manufacturer_id"
        adjustment = f" + coalesce((SELECT {delta} FROM d04_pairs), 0)" if before else ""
        checks.append(f"(SELECT count(*) FROM {table} WHERE {key}=ANY(owners)) <> {count}{adjustment}")
    return "IF " + " OR\n           ".join(checks) + """ THEN
            RAISE EXCEPTION 'Comptes incompatibles avec le plan de fusion';
        END IF;"""


def _merge(pairs, scope, expected):
    return (_begin() + _declarations(pairs, scope) + f"""
    CREATE TEMP TABLE d04_pairs ON COMMIT DROP AS
    SELECT p.* FROM {_values(pairs, _PAIR)}
    WHERE NOT EXISTS (SELECT FROM manufacturer_merge j WHERE j.dup_id=p.dup_id);
    IF EXISTS (SELECT FROM d04_pairs) THEN
        {_check_inputs()}
        {_check_counts(expected, before=True)}
        {_archive()}
        {_PAUSE}
        {_MOVE}
        {_RESUME}
        {_check_counts(expected)}
        IF protected_state IS DISTINCT FROM {_protected()} THEN
            RAISE EXCEPTION 'Colonnes ou numéros historiques modifiés';
        END IF;
        UPDATE manufacturer_merge SET moved=moved || jsonb_build_object('after', {_state()})
        WHERE moved->>'lot'=lot;
        UPDATE manufacturer_merge SET moved=moved || jsonb_build_object('seal', md5(dup_row::text || moved::text))
        WHERE moved->>'lot'=lot;
    END IF;
    {_verify_lot(pairs)}
""" + _END + "COMMIT;\n")


def _verify(pairs, scope):
    return (_begin(verify=True) + _declarations(pairs, scope) + _verify_lot(pairs) + _END
            + "\\echo D04 fusions OK\nROLLBACK;\n")


_RESTORE = """
    -- Toutes les lignes sont recréées en une instruction pour les références croisées.
    INSERT INTO manufacturer OVERRIDING SYSTEM VALUE
    SELECT (jsonb_populate_record(NULL::manufacturer, j.dup_row)).*
    FROM manufacturer_merge j WHERE j.moved->>'lot'=lot;

    UPDATE manufacturer h SET
        founded_year=(j.moved->'hist'->>'founded_year')::smallint,
        closed_year=(j.moved->'hist'->>'closed_year')::smallint,
        is_white_label=(j.moved->'hist'->>'is_white_label')::boolean,
        made_by_id=(j.moved->'hist'->>'made_by_id')::integer
    FROM manufacturer_merge j WHERE j.moved->>'lot'=lot AND h.id=j.hist_id;
    UPDATE manufacturer m SET made_by_id=j.dup_id
    FROM manufacturer_merge j, jsonb_array_elements_text(j.moved->'links') link
    WHERE j.moved->>'lot'=lot AND m.id=link.value::integer;

    FOR item IN SELECT * FROM manufacturer_merge WHERE moved->>'lot'=lot ORDER BY id DESC LOOP
        IF (item.moved->>'archived')::boolean THEN
            INSERT INTO manufacturer_serial_numbers OVERRIDING SYSTEM VALUE
            SELECT * FROM jsonb_populate_recordset(NULL::manufacturer_serial_numbers, item.moved->'serials');
        ELSE
            UPDATE manufacturer_serial_numbers SET manufacturer_id=item.dup_id
            WHERE manufacturer_id=item.hist_id AND id IN (
                SELECT value::integer FROM jsonb_array_elements_text(item.moved->'serial_ids'));
        END IF;

        DELETE FROM manufacturer_alias WHERE manufacturer_id=item.hist_id
        AND (id=(item.moved->>'added_alias')::integer OR id IN (
            SELECT (value->>'id')::integer FROM jsonb_array_elements(item.moved->'aliases')));
        INSERT INTO manufacturer_alias OVERRIDING SYSTEM VALUE
        SELECT * FROM jsonb_populate_recordset(NULL::manufacturer_alias, item.moved->'aliases');

        DELETE FROM manufacturer_fact WHERE manufacturer_id=item.hist_id AND id IN (
            SELECT (value->>'id')::integer FROM jsonb_array_elements(item.moved->'facts'));
        INSERT INTO manufacturer_fact OVERRIDING SYSTEM VALUE
        SELECT * FROM jsonb_populate_recordset(NULL::manufacturer_fact, item.moved->'facts');
    END LOOP;
"""


def _rollback(pairs, scope):
    return (_begin(rollback=True) + _declarations(pairs, scope) + f"""
    IF NOT EXISTS (SELECT FROM manufacturer_merge WHERE moved->>'lot'=lot) THEN RETURN; END IF;
    {_verify_lot(pairs)}
    {_PAUSE}
    {_RESTORE}
    {_RESUME}
    IF EXISTS (SELECT FROM manufacturer_merge WHERE moved->>'lot'=lot
               AND moved->'before' IS DISTINCT FROM {_state()}) THEN
        RAISE EXCEPTION 'Restauration incomplète';
    END IF;
    DELETE FROM manufacturer_merge WHERE moved->>'lot'=lot;
""" + _END + "COMMIT;\n")


def generate(manufacturer: Path, aliases: Path, serials: Path, facts: Path, candidates: Path, out: Path):
    chosen = decisions(candidates)
    rows = read_exports(manufacturer, aliases, serials, facts)
    pairs, scope = plan_pairs(chosen, *rows)
    expected = _expected_counts(pairs, rows)
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, sql in (("merge", _merge(pairs, scope, expected)), ("verify_merge", _verify(pairs, scope)),
                      ("rollback_merge", _rollback(pairs, scope))):
        destination = out / f"{name}.sql"
        temporary = destination.with_suffix(".part")
        temporary.write_text(sql, encoding="utf-8")
        temporary.chmod(0o600)
        temporary.replace(destination)
    return dict(fusions=len(pairs), deplaces=sum(p["serials"] for p in pairs if not p["archive"]),
                archives=sum(p["serials"] for p in pairs if p["archive"]))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("manufacturer", "aliases", "serials", "facts", "candidates", "out"):
        cli.add_argument(f"--{key}", type=Path, required=True)
    print(json.dumps(generate(**vars(cli.parse_args()))))
