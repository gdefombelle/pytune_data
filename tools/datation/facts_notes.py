"""Arbitrage prudent des notes historiques et rédaction déterministe."""
from collections import defaultdict
from hashlib import md5
import re
from typing import NamedTuple

MARKER = "[facts]"
_VERBS = re.compile(
    r"\b(?:is|are|was|were|has|have|had|be|became|made|makes|built|sold|owned|owns|"
    r"acquired|bought|founded|closed|produced|known|operated|established|manufactured|"
    r"est|sont|était|appartient|acheté|fondé|fermé|wurde|war|ist)\b", re.I,
)
_CONNECTORS = {"and", "of", "the", "de", "du", "des", "et", "und", "van", "von", "la", "le"}
_UNKNOWN = {"unknown", "none", "null", "n/a", "n.a", "independent", "inconnu", "aucun"}


class Period(NamedTuple):
    start: int | None
    end: int | None

    @property
    def open_ended(self):
        return self.end is None


def parse_years_active(value):
    """Les périodes D01 sans début (–1942) ne renseignent que la fin."""
    match = re.fullmatch(r"(\d{4})?\s*[-–]\s*(\d{4}|present|\?)?", (value or "").strip(), re.I)
    if not match:
        return None
    start, end = match.groups()
    if not start and not (end and end.isdigit()):
        return None
    return Period(int(start) if start else None, int(end) if end and end.isdigit() else None)


def company_note(note):
    """Un libellé ambigu n’est jamais converti en fait."""
    note = note.strip()
    if not note or len(note) >= 80 or note.casefold() in _UNKNOWN:
        return None
    if note.endswith(".") or _VERBS.search(note) or any(c.isdigit() for c in note):
        return None
    if not note[0].isupper() or any(not (c.isalpha() or c in " .&-'’") for c in note):
        return None
    words = re.findall(r"[^\W\d_]+", note, re.UNICODE)
    if not all(word[0].isupper() or word in _CONNECTORS for word in words):
        return None
    return note


def historical_notes(rows):
    candidates, review = [], []
    for row in rows:
        raw = row["notes"].strip()
        if row["acquired_by"] or not raw or len(raw) >= 80 or raw.startswith(MARKER):
            continue
        company = company_note(raw)
        if company:
            candidates.append(dict(manufacturer_id=int(row["id"]), field="acquired_by", value=company,
                                   source="notes", source_url=None, confidence=70, apply=False))
        else:
            review.append((row["id"], "note_ambigue"))
    return candidates, review


def _phrase(text):
    return text.rstrip(" .") + "."


def make_note(values, *, white_label=False, maker=None, aliases=()):
    place, country, founded, closed = (values.get(key) for key in ("place", "country", "founded_year", "closed_year"))
    period = parse_years_active(values.get("years_active"))
    if period:
        founded = founded or period.start
    can_close = not period or not period.open_ended
    region = f"{place} ({country})" if place and country else place or country
    sentences = []
    if founded and region:
        sentences.append(_phrase(f"Founded {founded} in {region}"))
    elif founded:
        sentences.append(_phrase(f"Founded {founded}"))
    elif region:
        sentences.append(_phrase(f"Based in {region}"))
    if white_label:
        sentences.append(_phrase(f"Stencil brand made by {maker}" if maker else "Stencil brand"))
    elif maker:
        sentences.append(_phrase(f"Instruments made by {maker}"))
    if closed and can_close:
        sentences.append(_phrase(f"Closed {closed}"))
    elif values.get("permanently_closed") == "true" and can_close:
        sentences.append("Permanently closed.")
    elif values.get("permanently_closed") == "false" and values.get("closed_year") is None:
        sentences.append("Listed as active.")
    if values.get("acquired_by"):
        sentences.append(_phrase(f"Acquired by {values['acquired_by']}"))
    if values.get("successor"):
        sentences.append(_phrase(f"Successor: {values['successor']}"))
    if aliases:
        sentences.append(_phrase("Also known as: " + ", ".join(sorted(set(aliases)))))
    note = MARKER
    for sentence in sentences:
        if len(note) + len(sentence) + 1 <= 600:
            note += " " + sentence
    return note if note != MARKER else None


def generated_notes(rows, facts, aliases):
    by_id = {int(row["id"]): row for row in rows}
    by_manufacturer = defaultdict(list)
    for fact in facts:
        by_manufacturer[fact["manufacturer_id"]].append(fact)
    generated = []
    for i, group in by_manufacturer.items():
        row = by_id[i]
        values = {k: row[k] or None for k in ("place", "country", "years_active", "founded_year", "closed_year",
                                            "permanently_closed", "acquired_by")}
        for fact in group:
            if fact["apply"] or fact["field"] == "successor":
                values[fact["field"]] = fact["value"]
        # Le false par défaut de D01 ne constitue pas un fait explicite d’activité.
        if row["permanently_closed"] == "false" and not any(
                f["field"] == "permanently_closed" and f["value"] == "false" for f in group):
            values["permanently_closed"] = None
        maker = by_id.get(int(row["made_by_id"])) if row["made_by_id"] else None
        note = make_note(values, white_label=row["is_white_label"] == "true",
                         maker=maker["company"] if maker else None, aliases=aliases.get(i, []))
        if note:
            generated.append(dict(manufacturer_id=i, field="notes", value=note, source="generated",
                                  source_url=None, confidence=100, apply=note not in row["notes"].split("\n\n")))
    return generated


def note_prefixes(rows):
    return [dict(id=int(row["id"]), size=len(row["notes"]),
                 digest=md5(row["notes"].encode("utf-8")).hexdigest()) for row in rows]
