"""D04. Rapprochements hors base, sans décision automatique ni export de repères."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
from pathlib import Path
import re

from unidecode import unidecode

from .normalize import match_key, match_words
from .serial_plan import SOURCE, estimate

FIELDS = ("dup_id", "dup_company", "hist_id", "hist_company", "regle", "dup_numeros", "hist_numeros",
          "accord_numeros", "dup_faits", "dup_alias", "liens_vers_dup", "proposition", "decision")

# match_words développe déjà certaines abréviations (Chas., Wm., Jno., etc.).
_GIVEN_NAMES = set("""
    adolf adolph albert alex alexander alfred aloys andre anton antonin august augustus
    balthasar bartholomew benjamin bernhard carl charles christian christopher claude
    daniel david drew ed edouard eduard edward emil ernest etienne eugene ferdinand
    frances francis frank franz fred frederick friedrich gaston george georg gustav
    hans heinrich henri henry jacob james jasper jean johann johannes john joseph
    julius karl louis lorenz ludwig max michael muzio nicolas nita oscar paul peter
    robert rudolf rudolph samuel sebastian shigeru stanley thomas wilhelm william
""".split())
_ABBREVIATIONS = set("alexr aug benj chas chr edw ferd fr fredk geo heinr jas jno joh jos saml th thos wm".split())
# Les suffixes juridiques et instrumentaux usuels sont déjà retirés par match_words.
_SUFFIXES = (("of", "new", "york"), ("america",), ("and", "son"), ("and", "sons"),
             ("and", "bro"), ("and", "bros"), ("and", "brother"), ("bros",), ("bro",))
_PRIORITY = ("prenom", "suffixe", "prenom_suffixe", "alias")


def _read(path, required):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"id", *required}.issubset(reader.fieldnames or ()):
            raise ValueError(f"Colonnes manquantes dans {path.name}")
        rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise ValueError(f"Ligne incomplète dans {path.name}")
    if len({int(row["id"]) for row in rows}) != len(rows):
        raise ValueError(f"Identifiant dupliqué dans {path.name}")
    return rows


def read_exports(manufacturer, aliases, serials, facts):
    """Retourne les quatre exports tels quels, y compris les colonnes hors rapprochement."""
    return (_read(manufacturer, ("company", "originated_by", "made_by_id")),
            _read(aliases, ("manufacturer_id", "alias", "match_key", "source")),
            _read(serials, ("manufacturer_id", "serial_number_int", "year")),
            _read(facts, ("manufacturer_id",)))


def candidate_name(company):
    # D01 peut avoir ajouté une année entre parenthèses pour lever une homonymie.
    return re.sub(r"\d+", "[…]", company)


def _forms(row):
    name = row["company"]
    bare = re.sub(r"\s*\([^()]*\)$", "", name)
    if bare != name and match_key(bare) == row.get("match_key"):
        name = bare
    words = match_words(name)
    raw = re.findall("[a-z0-9]+", unidecode(name).lower().replace("&", " and "))
    # Une abréviation de prénom change le mot, sans réduire le nombre de mots.
    if len(words) < len(raw):
        yield "".join(words), "suffixe"
    stripped = False
    while words:
        if stripped:
            yield "".join(words), "suffixe"
        for i, word in enumerate(words[:-1], 1):
            if not ((len(word) == 1 and word.isalpha()) or word in _GIVEN_NAMES or word in _ABBREVIATIONS):
                break
            yield "".join(words[i:]), "prenom_suffixe" if stripped else "prenom"
        suffix = next((s for s in _SUFFIXES if tuple(words[-len(s):]) == s), None)
        if not suffix:
            break
        # Un suffixe géographique peut suivre une raison sociale elle-même abrégée.
        words = match_words(" ".join(words[:-len(suffix)]))
        stripped = True


def _agreement(duplicate, historical, current_year):
    if not duplicate or not historical:
        return ""
    # Le dénominateur est l'ensemble des couples du doublon. Une réponse
    # antérieure/postérieure sans année chiffrée ne constitue pas un accord.
    historical = [(n, y) for n, y in historical if n is not None and y is not None]
    hits = 0
    for number, year in duplicate:
        if number is None or year is None:
            continue
        result, _ = estimate(historical, number, current_year)
        if result is not None and abs(result - year) <= 1:
            hits += 1
    return f"{hits / len(duplicate):.6f}"


def candidates(manufacturers, aliases, serials, facts):
    hist_by_key = defaultdict(set)
    by_id = {row["id"]: row for row in manufacturers}
    for row in manufacturers:
        if row["originated_by"] != SOURCE:
            key = row.get("match_key") or match_key(row["company"])
            if key:
                hist_by_key[key].add(row["id"])

    alias_keys = defaultdict(set)
    for row in aliases:
        if row["source"] == SOURCE:
            alias_keys[row["manufacturer_id"]].add(row["match_key"] or match_key(row["alias"]))
    alias_counts = Counter(row["manufacturer_id"] for row in aliases)
    fact_counts = Counter(row["manufacturer_id"] for row in facts)
    incoming = Counter(row["made_by_id"] for row in manufacturers)
    numbers = defaultdict(list)
    for row in serials:
        number = int(row["serial_number_int"]) if row["serial_number_int"] else None
        year = int(row["year"]) if row["year"] else None
        numbers[row["manufacturer_id"]].append((number, year))

    current_year = datetime.now().year
    result = []
    for dup in manufacturers:
        if dup["originated_by"] != SOURCE:
            continue
        i = dup["id"]
        matches = defaultdict(set)
        for key, rule in _forms(dup):
            for target in hist_by_key.get(key, ()):
                matches[target].add(rule)
        for key in alias_keys[i]:
            for target in hist_by_key.get(key, ()):
                matches[target].add("alias")
        # Une ligne par paire autorise un choix explicite de la cible sans colonne multivaluée.
        for j, rules in matches.items():
            rule = "ambigu" if len(matches) > 1 else min(rules, key=_PRIORITY.index)
            proposal = "" if rule == "ambigu" else ("a_examiner" if rule == "alias" else "fusion_probable")
            result.append(dict(
                dup_id=i, dup_company=candidate_name(dup["company"]),
                hist_id=j, hist_company=candidate_name(by_id[j]["company"]), regle=rule,
                dup_numeros=len(numbers[i]), hist_numeros=len(numbers[j]),
                accord_numeros=_agreement(numbers[i], numbers[j], current_year),
                dup_faits=fact_counts[i], dup_alias=alias_counts[i], liens_vers_dup=incoming[i],
                proposition=proposal, decision="",
            ))
    return sorted(result, key=lambda r: (-r["dup_numeros"], unidecode(r["dup_company"]).casefold(),
                                         int(r["dup_id"]), int(r["hist_id"])))


def generate(manufacturer: Path, aliases: Path, serials: Path, facts: Path, out: Path):
    rows = candidates(*read_exports(manufacturer, aliases, serials, facts))
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = out / "fusion_candidates.csv"
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as stream:
            if any(row.get("decision", "").strip() for row in csv.DictReader(stream)):
                raise ValueError("Le CSV contient déjà des décisions, choisir un autre dossier")
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return rows


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("manufacturer", "aliases", "serials", "facts", "out"):
        cli.add_argument(f"--{key}", type=Path, required=True)
    results = generate(**vars(cli.parse_args()))
    print("Paires", len(results), "règles", dict(Counter(r["regle"] for r in results)))
