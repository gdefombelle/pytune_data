"""Lecture hors ligne des fichiers OCR, par page imprimée puis par entrée."""
import argparse
from collections import Counter, defaultdict
import html
import json
from pathlib import Path
import re

from .normalize import display_name, instrument_scope, is_truncated_name, match_key, needs_review

_STATES = set(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM "
    "NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC USA".split()
)
_MARK = re.compile(r"[★*•♦☆]+")
_MARKDOWN_PREFIX = re.compile(r"^(?:#+\s*|[-*•]\s+)+")
_PAGE = re.compile(r"\d{1,3}")
_INLINE_DATE = re.compile(r"\s+(?=(?:circa|est\.\s*(?:(?:about|late)\s+)?|established)\s*\d{4}\b)", re.I)
_CELL = re.compile(r"(\d{4})\s*[-–—]\s*(\d+)")
_YEAR_START = re.compile(r"(?<!\S)\d{4}\s*[-–—]")
_FOUND = re.compile(r"\b(?:est\.\s*(?:(?:late|about)\s+)?|established\s+(?:[^.;]{1,60}?\bin\s+|in\s+)?)(\d{4})\b", re.I)
_CLOSED = re.compile(r"\b(?:discontinued\s+(?:in|about|after)|(?:out of business|closed|liquidated)\s+in|stopped\b[^.;]{0,60}?\bin)\s+(\d{4})\b", re.I)
_REL = re.compile(r"\b(see|name used by|made by)\s+(?:the\s+)?", re.I)
_SERIAL_REF = re.compile(r"\s+for (?:additional )?serial numbers?\b", re.I)
_BOOK_REF = re.compile(r"\bin\s+(?:the\s+)?(?:(?:front|back)\s+)?pages?\s+of\s+(?:this|the)\b", re.I)
_END = re.compile(r"[;!?]|\.(?=\s+|$)")
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
_ABBREVIATION = re.compile(r"\b(?:[^\W\d_]|co|bros|mfg|inc|ltd|st|corp|cie|jr|sr)$", re.I)
_SECONDARY = re.compile(r"\balso\s+(?:(?:made|built)\s+)?", re.I)
_NEXT_SENTENCE = re.compile(r"\s+(?:see\b|made by\b|name used by\b|est\.)", re.I)
_TARGET_END = re.compile(
    r"[,;]|\s+\(|\s+(?:with|sold|for|and\s+later|until|after|from|who|which)\b"
    r"|\s+in\s+(?:the\s+)?(?P<place>\d{4}\b|[^\W\d_])",
    re.I,
)


def _upper(text: str) -> bool:
    return text.isupper() and all(c.isalpha() or c.isdigit() or c in " &.'’-/–" for c in text)


def heading(line: str):
    line = _MARKDOWN_PREFIX.sub("", line.replace("**", "").replace("__", "")).strip()
    lead = line.startswith("✦")
    line = line.removeprefix("✦").strip()
    marker = _MARK.search(line)
    before = line[:marker.start()] if marker else line
    parts = [part.strip() for part in before.split(",")]
    if not _upper(parts[0]):
        parts[:1] = _INLINE_DATE.split(parts[0], maxsplit=1)
    if not _upper(parts[0]) or sum(c.isalpha() for c in parts[0]) < 2:
        return None
    segments = [parts.pop(0)]
    while parts and _upper(parts[0]):
        code = re.sub(r"[. ]", "", parts[0])
        if code in _STATES and parts[0] != "CO.":
            break
        segments.append(parts.pop(0))
    rest = ", ".join(parts).strip(" ,")
    white = bool(marker and not rest)
    trailing_comma = not rest and before.rstrip().endswith(",")
    if marker:
        rest = (rest + " " + line[marker.end():]).strip(" ,")
    return segments, rest, white, lead, trailing_comma


def _year(pattern, text, flags, name, hint):
    years = {int(y) for y in pattern.findall(text)}
    if len(years) == 1 and 1600 <= min(years) <= 2025:
        return years.pop()
    if years or re.search(hint, text, re.I):
        flags.append(name + "_uncertain")
    return None


def _relations(text: str):
    result = {"see": [], "made_by": [], "serials_see": []}
    pure = True
    last = 0
    narrative = []
    narrative_start = 0
    for hit in _REL.finditer(text):
        if hit.start() < last:
            continue
        if text[last:hit.start()].strip(" .;,"):
            pure = False
        end = None
        for stop in _END.finditer(text, hit.end()):
            abbreviation = _ABBREVIATION.search(text[hit.end():stop.start()]) if stop[0] == "." else None
            if (abbreviation and (len(abbreviation[0]) > 1 or abbreviation[0].isupper())
                    and not _NEXT_SENTENCE.match(text, stop.end())):
                continue
            end = stop
            break
        last = end.end() if end else len(text)
        phrase = text[hit.end():end.start() if end else last]
        kind = "see" if hit[1].lower() == "see" else "made_by"
        if kind == "see" and _BOOK_REF.search(phrase):
            narrative.extend((text[narrative_start:hit.end()], " " * len(phrase)))
            narrative_start = hit.end() + len(phrase)
            pure = False
            continue
        if kind == "see" and _SERIAL_REF.search(phrase):
            kind = "serials_see"
        if kind != "see":
            pure = False
        for stop in _TARGET_END.finditer(phrase):
            place = stop["place"]
            if place is None or place[0].isupper() or place.isdecimal():
                phrase = phrase[:stop.start()]
                break
        # Le nom d'une cible n'indique pas quels instruments fabrique l'entrée courante.
        narrative.extend((text[narrative_start:hit.end()], " " * len(phrase)))
        narrative_start = hit.end() + len(phrase)
        target = phrase.strip(" .;,")
        items = re.split(r"\s+(?:or|and)\s+", target, flags=re.I)
        if not all(item and item[0].isupper() for item in items):
            items = [target]
        for item in items:
            item = item.strip(" ,.")
            if item and item not in result[kind]:
                result[kind].append(item)
    result["is_redirect"] = bool(pure and result["see"] and not text[last:].strip(" .;,"))
    narrative.append(text[narrative_start:])
    return result, "".join(narrative)


def _first_sentence_end(text):
    for stop in _SENTENCE_END.finditer(text):
        prefix = text[:stop.start()]
        abbreviation = _ABBREVIATION.search(prefix)
        if stop[0] != ".":
            return stop.end()
        if not (abbreviation and (len(abbreviation[0]) > 1 or abbreviation[0].isupper())
                or re.search(r"\best$", prefix, re.I)):
            return stop.end()
    return len(text)


def _secondary_activity(text):
    for prefix in _SECONDARY.finditer(text):
        tail = text[prefix.end():]
        scope = instrument_scope("", [], tail)
        if scope and re.match(rf"{re.escape(scope['extrait'])}\b", tail):
            return True
    return False


def _entry_instrument_scope(entry, text, narrative):
    scope = instrument_scope(entry["display_name"], entry["segments"], narrative)
    if not scope:
        return None
    if scope["mixte"] or _secondary_activity(narrative):
        scope["mixte"] = True
    elif scope["source"] == "nom":
        scope["preuve"] = entry["raw_name"][:200]
    elif entry["serial_tables"]:
        return None
    else:
        word = re.search(rf"\b{re.escape(scope['extrait'])}\b", narrative)
        sentence_end = _first_sentence_end(text)
        if word.end() > max(sentence_end, 160):
            return None
        end = sentence_end if word.end() <= sentence_end else 160
        start = word.end() - 160 if word.end() > 200 else 0
        scope["preuve"] = text[start:min(end, start + 200)].strip()
    return scope


def _finish(entry):
    text = " ".join(entry.pop("_body")).strip()
    location = re.split(r"\b(?:est\.|established\b|\d{4}\b)|\.(?=\s|$)", text, maxsplit=1, flags=re.I)[0]
    if _REL.search(location) or re.match(r"(?i)(?:discontinued|out of business|closed|liquidated|stopped)\b", location):
        location = ""
    entry["location_raw"] = location.strip(" ,;-")[:120]
    entry["founded_year"] = _year(_FOUND, text, entry["flags"], "founded_year", r"\b(?:est\.|established\b)")
    entry["closed_year"] = _year(_CLOSED, text, entry["flags"], "closed_year",
                                 r"\b(?:discontinued|closed|liquidated|out of business|stopped)\b")
    relations, narrative = _relations(text)
    entry.update(relations)
    scope = _entry_instrument_scope(entry, text, narrative)
    if scope:
        entry["instrument_scope"] = scope
    if entry["serial_tables"]:
        entry["is_redirect"] = False
    return entry


def instrument_exclusions(entries):
    """Classe les entrées et les clés dont toutes les cibles connues sont exclues."""
    by_key = defaultdict(list)
    excluded = {}
    references = {}
    for entry in entries:
        ref = entry["entry_id"]
        name = entry["display_name"]
        by_key[match_key(name)].append(entry)
        scope = entry.get("instrument_scope") or instrument_scope(name, entry["segments"])
        if scope and not scope["mixte"] and (
                scope["source"] == "nom" or (scope.get("preuve") and not entry["serial_tables"])):
            proof = scope.get("preuve", name)
            excluded[ref] = (scope["motif"], f'{scope["source"]} : {scope["extrait"]}', proof[:200])
        elif entry["is_white_label"] or entry["is_redirect"]:
            targets = [(match_key(target), label, target) for field, label in (("see", "See"), ("made_by", "Made by"))
                       for target in entry[field]]
            if targets:
                references[ref] = targets

    while True:
        excluded_keys = {key: rows[0] for key, rows in by_key.items()
                         if all(row["entry_id"] in excluded for row in rows)}
        propagated = {}
        for ref, targets in references.items():
            if ref not in excluded and all(key in excluded_keys for key, _, _ in targets):
                key, label, name = targets[0]
                target = excluded_keys[key]
                motif, _, _ = excluded[target["entry_id"]]
                propagated[ref] = (motif.removesuffix("_cible") + "_cible",
                                   target["display_name"], f"{label} {name}"[:200])
        if not propagated:
            return excluded, excluded_keys
        excluded.update(propagated)


def _printed(markdown, fallback):
    """Les folios sont en pied, parfois groupés à la fin de la double page."""
    markdown = re.sub(r"(?im)^#*\s*©?\s*Copyright Notice[^\n]*\n\s*[^\n]+(?:\n(?!\s*$|\d{1,3}$)[^\n]+)*",
                      "", markdown)
    lines = [s.strip() for s in markdown.splitlines() if s.strip()]
    numbers = [s for s in lines if _PAGE.fullmatch(s)]
    if not numbers:
        return [], [([fallback], lines)]
    chunks = []
    headers = _PAGE.fullmatch(lines[0])
    pending = []
    group = []
    for line in lines:
        if _PAGE.fullmatch(line):
            if headers and group:
                chunks.append((pending, group))
                pending, group = [], []
            pending.append(line)
        else:
            if not headers and pending:
                chunks.append((pending, group))
                pending, group = [], []
            group.append(line)
    if group:
        chunks.append((pending or numbers[-1:], group))
    return numbers, chunks


def _lines(markdown):
    # Une ligne logique par rangée HTML, y compris les cellules multi-lignes.
    def table(match):
        cells = re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", match[0], re.I | re.S)
        return "\n|" + "|".join(" ".join(re.sub("<[^>]+>", "", c).split()) for c in cells) + "|\n"

    markdown = re.sub(r"<table\b.*?</table>", table, markdown, flags=re.I | re.S)
    for line in markdown.splitlines():
        line = html.unescape(line).strip()
        line = re.sub(r"\**\(Listing continued on next page\)\**", "", line, flags=re.I).strip()
        if line and not line.startswith("!["):
            yield line


def _cells(line):
    if line.startswith("|"):
        return [s.strip() for s in line.strip("|").split("|")
                if s.strip() and not re.fullmatch(r":?-+:?", s.strip())]
    if re.fullmatch(r"\d{4} is estimated|Other|Grand Pianos|Uprights|Last Number", line, re.I):
        return [line]
    if _YEAR_START.match(line):
        offsets = [m.start() for m in _YEAR_START.finditer(line)] + [len(line)]
        return [line[i:j].strip() for i, j in zip(offsets, offsets[1:])]
    return None


def _cell(raw):
    match = _CELL.fullmatch(raw)
    if match:
        return {"raw": raw, "year": int(match[1]), "serial": match[2]}
    return {"raw": raw, "unparsed": True}


def parse(src: Path, out: Path):
    files = sorted(src.glob("*.json"), key=lambda f: (int(re.search(r"\d+", f.name)[0]), f.name))
    if not files:
        raise ValueError(f"Aucun fichier OCR dans {src}")
    seen, ranks = set(), Counter()
    report = dict(files=len(files), pages_read=0, duplicate_pages=[], unnumbered_pages=[],
                  missing_pages=[], orphan_continuations=[],
                  entries=0, white_labels=0, lead_markers=0, redirects=0, entries_with_tables=0,
                  parsed_cells=0, unparsed_cells=0, name_reviews=0)
    out.mkdir(parents=True, exist_ok=True)
    entry = None
    in_table = False
    records = []
    with (out / "ref_2017_entries.jsonl").open("w", encoding="utf-8") as stream:
        def emit():
            record = _finish(entry)
            report["entries"] += 1
            report["white_labels"] += record["is_white_label"]
            report["lead_markers"] += record["lead_marker"]
            report["redirects"] += record["is_redirect"]
            report["entries_with_tables"] += bool(record["serial_tables"])
            report["name_reviews"] += bool({"name_review", "tronque"}.intersection(record["flags"]))
            records.append(record)

        for file in files:
            for index, page in enumerate(json.loads(file.read_text(encoding="utf-8"))["pages"]):
                report["pages_read"] += 1
                ref = f"{file.name}#{index}"
                numbers, chunks = _printed(page["markdown"], f"ocr{report['pages_read']:03d}")
                if not numbers:
                    report["unnumbered_pages"].append(ref)
                elif seen.issuperset(numbers):
                    report["duplicate_pages"].append({"ocr": ref, "pages": numbers})
                    if entry:
                        emit()
                        entry = None
                    continue
                seen.update(numbers)
                first_line = True
                orphan = False
                for pages, lines in chunks:
                    first = pages[0]
                    in_table = False
                    for line in _lines("\n\n".join(lines)):
                        cells = _cells(line)
                        if first_line and index == 0 and entry and cells is None:
                            emit()
                            entry = None
                        first_line = False
                        head = heading(line) if cells is None else None
                        if head:
                            if entry:
                                emit()
                            segments, body, white, lead, trailing_comma = head
                            ranks[first] += 1
                            comma = "," if trailing_comma else ""
                            name = display_name(segments) + comma
                            flags = []
                            if is_truncated_name(name):
                                flags.append("tronque")
                            elif needs_review(segments):
                                flags.append("name_review")
                            entry = dict(entry_id=f"p{first}-{ranks[first]:03d}", pages=list(pages),
                                         raw_name=", ".join(segments) + comma, segments=segments, display_name=name,
                                         match_key=match_key(name), is_white_label=white, lead_marker=lead,
                                         serial_tables=[], flags=flags, _body=[body] if body else [])
                        elif entry:
                            entry["pages"].extend(p for p in pages if p not in entry["pages"])
                            if cells is None:
                                entry["_body"].append(line)
                            elif cells:
                                if not in_table:
                                    entry["serial_tables"].append({"page": first, "cells": []})
                                for raw in cells:
                                    cell = _cell(raw)
                                    report["unparsed_cells" if cell.get("unparsed") else "parsed_cells"] += 1
                                    entry["serial_tables"][-1]["cells"].append(cell)
                        else:
                            orphan = True
                        in_table = cells is not None and (in_table or bool(cells))
                if orphan:
                    report["orphan_continuations"].append({"ocr": ref, "pages": numbers})
                if first_line and entry:
                    emit()
                    entry = None
        if entry:
            emit()
        excluded, _ = instrument_exclusions(records)
        for record in records:
            if record["entry_id"] in excluded:
                motif, _, _ = excluded[record["entry_id"]]
                record["excluded"] = motif.removesuffix("_cible")
                for table in record["serial_tables"]:
                    table["excluded"] = record["excluded"]
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    if seen:
        printed = {int(number) for number in seen}
        report["missing_pages"] = [page for page in range(min(printed), max(printed) + 1)
                                   if page not in printed]
    (out / "parse_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--src", required=True, type=Path)
    cli.add_argument("--out", required=True, type=Path)
    args = cli.parse_args()
    print(json.dumps(parse(args.src, args.out), ensure_ascii=False))
