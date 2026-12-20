"""Normalisation sans accès à la base ni modification des libellés de référence."""
import re

from rapidfuzz import fuzz
from unidecode import unidecode

_PARTICLES = {"de", "van", "von", "der", "la", "le"}
_BUSINESS = set("CO COMPANY PIANO PIANOS ORGAN ORGANS BROS SONS SON MFG INC LTD CORP".split())
_SUFFIXES = set(
    "co company corp corporation inc incorporated ltd limited llc gmbh ag sa cie "
    "mfg manufacturing piano pianos pianoforte pianofortes kg group".split()
)
_EQUIVALENTS = {
    "brothers": "bros", "gebruder": "bros", "gebrueder": "bros", "gebr": "bros",
    "freres": "bros", "brodrene": "bros",
    "sohne": "sons", "soehne": "sons", "fils": "sons", "sohn": "son",
    "chas": "charles", "wm": "william", "geo": "george", "jas": "james",
    "thos": "thomas", "ferd": "ferdinand", "jno": "john", "saml": "samuel",
    "benj": "benjamin", "edw": "edward",
}
_FAMILY_WORDS = {"and", "son", "sons", "bros"}
_SURNAME_IGNORED = _FAMILY_WORDS | set(
    "piano pianos organ organs player players grand upright company co music musical "
    "instrument instruments american automatic electric art apartment studio the de von van la le".split()
)
_TRUNCATED_NAME = re.compile(r"(?:[&,/\-]|\b(?:and|de|the))$", re.I)
_OTHER_INSTRUMENT = re.compile(
    r"\b(?:(?P<orgue>(?:reed\s+)?organs?|orgel\w*|harmoniums?|melodeons?)"
    r"|(?P<clavecin>harpsichords?|clavichords?|virginals?)|(?P<orchestrion>orchestrions?))\b",
    re.I,
)
_PIANO = re.compile(r"\b(?:piano(?:forte)?s?|spinets?|grands?|uprights?|player)\b", re.I)


def _personal(segment: str) -> bool:
    words = segment.upper().split()
    if not words or "&" in segment:
        return False
    if all(re.fullmatch(r"(?:[^\W\d_]\.)+|[^\W\d_]", word) for word in words):
        return True
    return len(words) <= 2 and not (_BUSINESS & set(re.findall(r"[A-Z]+", unidecode(segment.upper()))))


def needs_review(segments: list[str]) -> bool:
    return len(segments) > 1 and not (len(segments) == 2 and _personal(segments[1]))


def display_name(segments: list[str]) -> str:
    parts = [s.strip() for s in segments if s.strip()]
    if len(parts) == 2 and not needs_review(parts):
        parts = [parts[1] + " " + parts[0]]
    words = ", ".join(parts).split()
    return " ".join(
        word.lower() if 0 < i < len(words) - 1 and word.lower() in _PARTICLES else word.title()
        for i, word in enumerate(words)
    )


def match_words(name: str) -> list[str]:
    # « X, Y & Co. » et « X & Y » désignent le même binôme.
    cleaned = unidecode(name).lower()
    cleaned = re.sub(r"^([^,&]+),\s*([^,&]+)\s*&\s*(?:co\.?|company)\s*$", r"\1 and \2", cleaned)
    cleaned = cleaned.replace("&", " and ")
    words = [_EQUIVALENTS.get(word, word) for word in re.findall("[a-z0-9]+", cleaned)]
    original = words.copy()
    while words:
        suffix = words[-1]
        if suffix in _SUFFIXES:
            words.pop()
        elif words[-2:] in (["musical", "instrument"], ["musical", "instruments"]):
            del words[-2:]
        else:
            break
        if words and (words[-1] == "and" or (suffix == "cie" and words[-1] == "et")):
            words.pop()
    if words and words[-1] == "and":
        words.pop()
    return words or original


def match_key(name: str) -> str:
    return "".join(match_words(name))


def surname(words: list[str]) -> str | None:
    return next((word for word in reversed(words) if word not in _SURNAME_IGNORED), None)


def given_initial(words: list[str]) -> str | None:
    personal = [word for word in words if word not in _SURNAME_IGNORED]
    return personal[0][0] if len(personal) >= 2 and personal[0][0].isalpha() else None


def similarity_key(words: list[str]) -> str:
    return "".join(word for word in words if word not in _FAMILY_WORDS)


def is_truncated_name(name: str) -> bool:
    return bool(_TRUNCATED_NAME.search(name.rstrip()))


def similar(a: str, b: str) -> float:
    """Les deux arguments sont des clés déjà calculées."""
    return fuzz.ratio(a, b) / 100


def instrument_scope(name: str, segments: list[str], text: str = "") -> dict | None:
    heading = " ".join((name, *segments))
    named = _OTHER_INSTRUMENT.search(heading)
    instrument = named or _OTHER_INSTRUMENT.search(text)
    if not instrument:
        return None
    piano = _PIANO.search(heading) or _PIANO.search(text)
    return dict(motif=instrument.lastgroup, source="nom" if named else "texte",
                extrait=instrument[0], mixte=bool(piano))
