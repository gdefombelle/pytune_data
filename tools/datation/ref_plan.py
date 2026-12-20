"""Plan déterministe et listes de revue. Aucun accès à PostgreSQL."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import md5
from itertools import combinations
import json
from pathlib import Path
import re

from unidecode import unidecode

from .normalize import (
    display_name, given_initial, is_truncated_name, match_key, match_words, similar, similarity_key, surname,
)
from .ref_parse import instrument_exclusions

BASIC = ("id", "company", "originated_by", "status")
FULL = ("id", "company", "place", "country", "years_active", "notes", "status", "originated_by")
REVIEWS = {
    "names": ("entry_id", "company", "reason", "values"),
    "homonyms": ("entry_id", "match_key", "company", "location_raw", "reason"),
    "matches": ("entry_id", "match_key", "existing_id", "existing_company", "score", "reason", "entry_ids", "bloque"),
    "relations": ("entry_id", "kind", "target", "reason"),
    "excluded": ("entry_id", "display_name", "motif", "extrait"),
}


def _existing(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not set(BASIC + ("normalized_name",)).issubset(reader.fieldnames or []):
            raise ValueError("En-tête de manufacturer_existing.csv incomplet")
        fields = FULL if set(FULL).issubset(reader.fieldnames) else BASIC
        rows = sorted(reader, key=lambda r: int(r["id"]))
    ids = {int(row["id"]) for row in rows}
    if len(ids) != len(rows) or any(row["originated_by"] == "ref_2017" for row in rows):
        raise ValueError("Utiliser l'export avant import, sans doublons d'id")
    # Même encodage que le string_agg SQL, y compris les virgules et retours à la ligne.
    raw = "\n".join("|".join(row[key].encode("utf-8").hex() for key in fields) for row in rows)
    return rows, dict(count=len(rows), max_id=max(ids, default=None), columns=fields,
                      md5=md5(raw.encode("ascii")).hexdigest())


def _spelling(entry):
    parts = entry["segments"]
    if (len(parts) >= 3 and all(len(p.split()) == 1 for p in parts)
            and all(similar(match_key(a), match_key(b)) >= .70 for a, b in combinations(parts, 2))):
        entry["display_name"] = display_name(parts[:1])
        entry["spellings"] = [display_name([p]) for p in parts[1:]]
    return entry


def _union(group, field):
    return list(dict.fromkeys(item for e in group for item in e.get(field, [])))


def _merge(group, reviews):
    first = group[0]
    row = dict(source_key="ref_2017:" + first["entry_id"], company=first["display_name"],
               match_key=first["match_key"], is_white_label=first["is_white_label"],
               source_ref=",".join(_union(group, "pages")))
    for field in ("founded_year", "closed_year"):
        years = sorted({e[field] for e in group if e[field] is not None})
        row[field] = years[0] if len(years) == 1 else None
        if len(years) > 1:
            reviews["names"].append((first["entry_id"], row["company"], field + "_conflict", years))
    # Les tables restent dans le JSONL. Les références forment leur union sans en recopier les cellules.
    row["entry_ids"] = [e["entry_id"] for e in group]
    row["serial_tables"] = list(dict.fromkeys(
        (e["entry_id"], i) for e in group for i in range(len(e["serial_tables"]))))
    for field in ("see", "made_by", "serials_see", "spellings"):
        row[field] = _union(group, field)
    return row


def _location(value):
    return re.sub("[^a-z0-9]", "", unidecode(value).lower())


def _suffix(row, location):
    # Ne jamais ajouter une description au nom de l'entreprise.
    town = location.split(",")[0].strip()
    if (town and len(town.split()) <= 5 and all(c.isalpha() or c in " .-'’" for c in town)
            and all(w[0].isupper() or w in {"de", "la", "am", "sur", "on", "an", "der"}
                    for w in town.split())):
        return town
    return str(row["founded_year"] or row["entry_ids"][0])


def _groups(entries, reviews):
    by_key = defaultdict(list)
    for entry in entries:
        by_key[entry["match_key"]].append(entry)
    for key, group in by_key.items():
        locations = list(dict.fromkeys(_location(e["location_raw"]) for e in group if _location(e["location_raw"])))
        if len(locations) <= 1:
            yield _merge(group, reviews), False
            continue
        # Un lieu absent ne doit pas servir de pont entre deux maisons distinctes.
        groups = defaultdict(list)
        for e in group:
            groups[_location(e["location_raw"])].append(e)
        rows = [(_merge(g, reviews), g[0]["location_raw"]) for g in groups.values()]
        labels = Counter(_suffix(row, loc) for row, loc in rows)
        for row, loc in rows:
            suffix = _suffix(row, loc)
            if labels[suffix] > 1:
                suffix = row["entry_ids"][0]
            row["company"] += f" ({suffix})"
            reviews["homonyms"].append((row["entry_ids"][0], key, row["company"], loc, "lieux_distincts"))
            yield row, True


def _match_reviews(words, exact, existing_names, white):
    if exact:
        reason = "marque_blanche_vs_existant" if white else "ambiguous"
        return [(row, "1.000000", reason, True) for row in exact]

    family = surname(words)
    initial = given_initial(words)
    reduced = similarity_key(words)
    candidates = []
    for row, other_family, other_initial, other_reduced in existing_names:
        score = similar(reduced, other_reduced) if min(len(reduced), len(other_reduced)) >= 5 else None
        is_similar = score is not None and score >= .80
        if white:
            if is_similar:
                candidates.append((row, f"{score:.6f}", "marque_blanche_similaire", False))
            continue
        if not family or not other_family:
            continue
        if family == other_family:
            if reduced != family and (initial is None or initial != other_initial):
                continue
            reason = "meme_nom_de_famille"
        elif is_similar:
            reason = "similar"
        else:
            continue
        candidates.append((row, f"{score:.6f}" if score is not None else "", reason, True))
    return candidates


def _resolve(plan, redirects, reviews, excluded_targets):
    by_key = defaultdict(list)
    rows = plan["insert"] + plan["update"]
    for row in rows:
        by_key[row["match_key"]].append(row["source_key"])
    seen = set()

    def alias(owner, name, kind, entry_id):
        key = match_key(name)
        if key in excluded_targets or owner in by_key[key] or (owner, key) in seen:
            return
        if not key or len(name) > 120 or len(key) > 120:
            reviews["relations"].append((entry_id, kind, name, "invalid_alias"))
            return
        seen.add((owner, key))
        plan["alias"].append(dict(source_key=owner, alias=name, match_key=key, kind=kind))

    for row in rows:
        for name in row.pop("spellings"):
            alias(row["source_key"], name, "spelling", row["entry_ids"][0])
        targets = row.pop("made_by")
        for name in targets:
            owners = by_key[match_key(name)]
            if len(owners) == 1 and owners[0] != row["source_key"]:
                plan["made_by"].append(dict(source_key=row["source_key"], target=owners[0]))
                break
        else:
            if targets:
                reviews["relations"].append((row["entry_ids"][0], "made_by", " / ".join(targets),
                                             "unresolved_ambiguous_or_self"))
    for entry in redirects:
        for name in entry["see"]:
            owners = by_key[match_key(name)]
            if len(owners) == 1:
                alias(owners[0], entry["display_name"], "see", entry["entry_id"])
            else:
                reviews["relations"].append((entry["entry_id"], "see", name, "unresolved_or_ambiguous"))


def plan_import(entries: Path, existing: Path, out: Path):
    rows, snapshot = _existing(existing)
    by_key = defaultdict(list)
    existing_names = []
    for row in rows:
        words = match_words(row["company"])
        by_key["".join(words)].append(row)
        existing_names.append((row, surname(words), given_initial(words), similarity_key(words)))
    with entries.open(encoding="utf-8") as stream:
        data = [json.loads(line) for line in stream if line.strip()]
    by_id = {entry["entry_id"]: entry for entry in data}
    if len(by_id) != len(data):
        raise ValueError("Identifiants ref_2017 en double")
    reviews = {k: [] for k in REVIEWS}
    plan = dict(existing=snapshot, insert=[], update=[], alias=[], made_by=[])
    exclusions, excluded_targets = instrument_exclusions(data)
    existing_excluded = set()
    eligible = []
    for entry in data:
        ref = entry["entry_id"]
        if ref in exclusions:
            name = entry["display_name"]
            motif, excerpt = exclusions[ref]
            reviews["excluded"].append((ref, name, motif, excerpt))
            key = match_key(name)
            for existing_row in by_key.get(key, []):
                existing_excluded.add(key)
                existing_motif = motif.removesuffix("_cible") + "_existant"
                reviews["excluded"].append((ref, name, existing_motif,
                                            f'Fiche {existing_row["id"]} · {existing_row["company"]}'))
            continue
        if is_truncated_name(entry["display_name"]):
            reviews["names"].append((ref, entry["display_name"], "tronque", ""))
            continue
        if "name_review" in entry["flags"]:
            reviews["names"].append((ref, entry["display_name"], "name_review", ""))
        if not entry["is_redirect"]:
            _spelling(entry)
        entry["match_key"] = match_key(entry["display_name"])
        for field in ("see", "made_by", "serials_see"):
            entry[field] = [target for target in entry[field] if match_key(target) not in excluded_targets]
        eligible.append(entry)

    house_keys = {e["match_key"] for e in eligible if not e["is_white_label"]}
    manufacturers, redirects = [], []
    ambiguous = {}

    def review_matches(key, name, entry_ids, white):
        candidates = _match_reviews(match_words(name), by_key.get(key, []), existing_names, white)
        for candidate, score, reason, blocks in candidates:
            existing_id = candidate["id"]
            values = (entry_ids[0], key, existing_id, candidate["company"], score, reason)
            if reason == "ambiguous":
                _, ids = ambiguous.setdefault(existing_id, (values, []))
                ids.extend(entry_ids)
            else:
                reviews["matches"].append((*values, ",".join(entry_ids), "oui" if blocks else "non"))
        return any(blocks for _, _, _, blocks in candidates)

    for entry in eligible:
        ref, key, name = (entry[field] for field in ("entry_id", "match_key", "display_name"))
        white = entry["is_white_label"]
        if white and key in house_keys:
            reviews["homonyms"].append((ref, key, name, entry["location_raw"], "marque_blanche_vs_maison"))
        elif not entry["is_redirect"]:
            manufacturers.append(entry)
        elif not white or not review_matches(key, name, [ref], white):
            redirects.append(entry)

    for item, homonym in _groups(manufacturers, reviews):
        key = item["match_key"]
        ref = item["entry_ids"][0]
        white = item["is_white_label"]
        name = by_id[ref]["display_name"]
        exact = by_key.get(key, [])
        if white and exact:
            review_matches(key, name, item["entry_ids"], white)
            continue
        if len(item["company"]) > 60 or not key or len(key) > 120 or len(item["source_ref"]) > 40:
            reviews["names"].append((ref, item["company"], "invalid_length_or_key", ""))
            continue
        if len(exact) == 1 and not homonym and not white and key not in existing_excluded:
            item["id"] = int(exact[0]["id"])
            plan["update"].append(item)
            continue
        if not review_matches(key, name, item["entry_ids"], white):
            plan["insert"].append(item)
    reviews["matches"].extend((*values, ",".join(dict.fromkeys(ids)), "oui") for values, ids in ambiguous.values())
    _resolve(plan, redirects, reviews, excluded_targets)
    out.mkdir(parents=True, exist_ok=True)
    for kind, header in REVIEWS.items():
        with (out / f"review_{kind}.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(reviews[kind])
    report = {key: len(plan[key]) for key in ("insert", "update", "alias", "made_by")}
    report.update({f"review_{key}": len(values) for key, values in reviews.items()})
    for name, result in (("plan", plan), ("plan_report", report)):
        (out / f"{name}.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("entries", "existing", "out"):
        cli.add_argument("--" + key, required=True, type=Path)
    print(json.dumps(plan_import(**vars(cli.parse_args()))))
