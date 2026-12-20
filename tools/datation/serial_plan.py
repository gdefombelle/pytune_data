"""Plan D03 hors ligne. Les couples internes restent en mémoire, hors CSV et JSON."""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from datetime import datetime
from hashlib import md5, sha256
import json
import os
from pathlib import Path
import re

CUTOFF = 1965
SOURCE = "ref_2017"
HISTORICAL = ("id", "manufacturer_id", "serial_number", "year", "notes", "kind", "serial_number_int")
INPUTS = ("entries", "plan", "existing", "serials")


@dataclass(frozen=True)
class Point:
    year: int
    serial: str
    folio: str
    table: tuple

    @property
    def number(self):
        return int(self.serial)

    @property
    def internal(self):
        return self.year > CUTOFF


def _csv(path, fields):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not set(fields).issubset(reader.fieldnames or ()):
            raise ValueError(f"Colonnes manquantes dans {path.name}")
        rows = list(reader)
    if any(None in r or None in r.values() for r in rows):
        raise ValueError(f"Ligne incomplète dans {path.name}")
    if len({int(r["id"]) for r in rows}) != len(rows):
        raise ValueError(f"Identifiant en double dans {path.name}")
    return rows


def digest(rows, fields):
    # Même encodage que le string_agg de serial_sql. Aucune note dans le plan.
    content = "\n".join("|".join(str(row[k]).encode().hex() for k in fields) for row in rows)
    return md5(content.encode("ascii")).hexdigest()


def _owners(manufacturers, plan):
    main, merged = {}, {}
    for i, row in manufacturers.items():
        key = row["source_key"]
        if key.startswith(SOURCE + ":"):
            ref = key.split(":", 1)[1]
            if not ref or ref in main:
                raise ValueError("Clé source principale invalide ou dupliquée")
            main[ref] = i
    for item in plan["insert"] + plan["update"]:
        owner = main.get(item["source_key"].removeprefix(SOURCE + ":"))
        if owner is None:
            continue
        for ref in item["entry_ids"]:
            if ref not in main and merged.setdefault(ref, owner) != owner:
                raise ValueError("Entrée regroupée attribuée à plusieurs fabricants")
    return main, merged


def invalid_reason(serial):
    if any(c.isalpha() for c in serial):
        return "numero_alphanumerique"
    if len(serial) > 50:
        return "numero_trop_long"
    if not re.fullmatch("[0-9]+", serial) or int(serial) == 0:
        return "numero_invalide"
    if int(serial) > 2_147_483_647:
        return "hors_entier"
    return None


def _overlap(points):
    tables = defaultdict(list)
    for p in points:
        tables[p.table].append(p)
    # Des usines aux plages de numéros communes rendent la recherche ambiguë,
    # même si leurs périodes sont disjointes.
    ranges = sorted((min(p.year for p in group), max(p.year for p in group),
                     min(p.number for p in group), max(p.number for p in group))
                    for group in tables.values())
    return any(a[1] >= b[0] or a[3] >= b[2] for a, b in zip(ranges, ranges[1:]))


def clean(points):
    """Isole les années ambiguës puis garde une plus longue suite strictement croissante."""
    if _overlap(points):
        return [], [(p, "tableaux_multiples") for p in points]
    by_year = defaultdict(list)
    for p in points:
        by_year[p.year].append(p)
    rejected, candidates = [], []
    for _, group in sorted(by_year.items()):
        if len({p.number for p in group}) > 1:
            rejected.extend((p, "annee_double") for p in group)
        else:
            candidates.append(group[0])
            rejected.extend((p, "doublon") for p in group[1:])

    # Un seul numéro OCR trop grand ne doit pas faire rejeter toute la suite.
    # Longueur maximale à partir de chaque point. À longueur égale, préférer
    # la première année disponible plutôt que le dernier numéro observé.
    tails, lengths = [], []
    for p in reversed(candidates):
        pos = bisect_left(tails, -p.number)
        lengths.append(pos + 1)
        if pos == len(tails):
            tails.append(-p.number)
        else:
            tails[pos] = -p.number
    kept, needed = [], len(tails)
    for p, length in zip(candidates, reversed(lengths)):
        if length >= needed and (not kept or p.number > kept[-1].number):
            kept.append(p)
            needed -= 1
        else:
            rejected.append((p, "non_monotone"))
    return kept, rejected


def estimate(history, number, current_year):
    """get_serial_number_info hors base. À égalité de tri, conserver l'ordre de l'export."""
    if not number or not history:
        return None, "indisponible"
    last, year = max(history, key=lambda pair: pair[0])
    if number <= last:
        lower = max((pair for pair in history if pair[0] <= number), key=lambda pair: pair[0], default=None)
        return (lower[1], "borne") if lower else (None, "anterieur")
    recent = sorted(history, key=lambda pair: pair[1], reverse=True)[:5]
    span = recent[0][1] - recent[-1][1]
    growth = recent[0][0] - recent[-1][0]
    if span <= 0 or growth <= 0:
        return None, "posterieur"
    result = year + round((number - last) / (growth / span))
    return min(result, year + 15, current_year + 5), "extrapolation"


def _compare(i, company, history, points, current_year, details, modes):
    differences = []
    for p in sorted(points, key=lambda item: item.year):
        calculated, mode = estimate(history, p.number, current_year)
        modes[mode] += 1
        delta = None if calculated is None else calculated - p.year
        if delta is not None:
            differences.append(abs(delta))
        if not p.internal:
            details.append((i, company, p.folio, p.serial, p.year, calculated, delta, mode))
    n = len(differences)
    return dict(manufacturer_id=i, company=company, couples=len(points), internes=sum(p.internal for p in points),
                comparables=n, sans_date=len(points) - n,
                part_moins_un_an=differences.count(0) / n if n else None,
                part_un_an_inclus=sum(d <= 1 for d in differences) / n if n else None,
                ecart_max=max(differences, default=None))


def _read_points(entries, main, merged, counts, review):
    groups = defaultdict(list)
    ignored, seen = set(), set()
    with entries.open(encoding="utf-8") as stream:
        for entry in map(json.loads, stream):
            ref = entry["entry_id"]
            if ref in seen:
                raise ValueError("Entrée JSONL dupliquée")
            seen.add(ref)
            owner = main.get(ref, merged.get(ref))
            for idx, table in enumerate(entry["serial_tables"]):
                for cell in table["cells"]:
                    if cell.get("unparsed"):
                        counts["cellules_non_parsees"] += 1
                        continue
                    counts["couples"] += 1
                    if entry.get("excluded") or table.get("excluded"):
                        counts["exclus"] += 1
                        continue
                    if owner is None:
                        ignored.add(ref)
                        counts["sans_fabricant"] += 1
                        continue
                    counts["principaux" if ref in main else "regroupes"] += 1
                    p = Point(cell["year"], str(cell["serial"]), str(table["page"]), (ref, idx))
                    if type(p.year) is not int or not 1000 <= p.year <= 9999:
                        raise ValueError("Année de cellule invalide")
                    if not p.folio.strip() or len(p.folio) > 40:
                        raise ValueError("Folio invalide")
                    reason = invalid_reason(p.serial)
                    if reason:
                        review(owner, p, reason)
                    else:
                        groups[owner].append(p)
    counts["entrees_sans_fabricant"] = len(ignored)
    return groups


def prepare(entries, plan, existing, serials, current_year):
    manufacturers = {int(row["id"]): row for row in _csv(existing, ("id", "company", "source_key"))}
    main, merged = _owners(manufacturers, json.loads(plan.read_text(encoding="utf-8")))
    historical = _csv(serials, HISTORICAL)
    history = defaultdict(list)
    for row in historical:
        owner = int(row["manufacturer_id"])
        if owner not in manufacturers:
            raise ValueError("Fabricant historique absent de l'export")
        history[owner].append((int(row["serial_number_int"]), int(row["year"])))
    counts, reasons, compared_reasons, modes = Counter(), Counter(), Counter(), Counter()
    review_rows, details, summaries, inserts = [], [], [], []
    hidden = Counter()

    def review(i, p, reason, *, compared=False):
        if compared:
            compared_reasons[reason] += 1
        else:
            reasons[reason] += 1
        if p.internal:
            hidden[i, reason] += 1
        else:
            # Aucun texte OCR libre, y compris en cas de numéro invalide.
            serial = p.serial if not invalid_reason(p.serial) else None
            review_rows.append((i, reason, p.folio, p.year, serial, False, 1, i in history))

    groups = _read_points(entries, main, merged, counts, review)
    for i, points in sorted(groups.items()):
        owner = manufacturers[i]
        kept, rejected = clean(points)
        for p, reason in rejected:
            review(i, p, reason, compared=i in history)
        if i in history:
            # Même les séries concurrentes doivent pouvoir être arbitrées par le métier.
            summaries.append(_compare(i, owner["company"], history[i], points, current_year, details, modes))
            counts["compares"] += len(points)
            counts["compares_internes"] += sum(p.internal for p in points)
            continue
        for p in kept:
            inserts.append(dict(manufacturer_id=i, source_key=owner["source_key"], year=p.year,
                                serial_number=p.serial, source_ref=p.folio, internal_only=p.internal))
    review_rows.extend((i, reason, None, None, None, True, n, i in history)
                       for (i, reason), n in sorted(hidden.items()))
    counts.update(inserts=len(inserts), internes=sum(r["internal_only"] for r in inserts),
                  fabricants_inseres=len({r["manufacturer_id"] for r in inserts}),
                  fabricants_compares=len(summaries), en_revue=sum(reasons.values()),
                  compares_en_revue=sum(compared_reasons.values()))
    if counts["couples"] != sum(counts[k] for k in ("inserts", "compares", "en_revue", "exclus", "sans_fabricant")):
        raise ValueError("Comptage des couples incohérent")
    original = sorted(historical, key=lambda row: int(row["id"]))
    snapshot = dict(count=len(original), max_id=int(original[-1]["id"]) if original else None,
                    md5=digest(original, HISTORICAL))
    report = dict(comptes=counts, motifs=reasons, motifs_comparaison=compared_reasons,
                  methodes=modes, historique=snapshot)
    return report, inserts, review_rows, details, summaries


def _write(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        writer.writerows(rows)


def generate(entries: Path, plan: Path, existing: Path, serials: Path, out: Path):
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    inputs = dict(entries=entries, plan=plan, existing=existing, serials=serials)
    # Le générateur SQL relira les mêmes sources. Le plan ne sérialise aucun couple.
    files = {key: dict(path=os.path.relpath(path, out), sha256=sha256(path.read_bytes()).hexdigest())
             for key, path in inputs.items()}
    current_year = datetime.now().year
    report, _, review, details, summaries = prepare(**inputs, current_year=current_year)
    _write(out / "review_serials.csv", ("manufacturer_id", "motif", "folio", "year", "serial_number",
                                        "internal_only", "couples", "deja_numerote"), review)
    _write(out / "compare_serials.csv", ("manufacturer_id", "company", "folio", "serial_number", "year",
                                         "year_existing", "ecart", "methode"), details)
    fields = ("manufacturer_id", "company", "couples", "internes", "comparables", "sans_date",
              "part_moins_un_an", "part_un_an_inclus", "ecart_max")
    _write(out / "compare_serials_summary.csv", fields, ([s[k] for k in fields] for s in summaries))
    result = dict(report, files=files, current_year=current_year)
    (out / "serial_plan.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in (*INPUTS, "out"):
        cli.add_argument(f"--{key}", type=Path, required=True)
    print(json.dumps(generate(**vars(cli.parse_args()))))
