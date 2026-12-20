import csv
import json
from pathlib import Path

import pytest

from tools.datation.normalize import display_name, match_key, match_words, similar, surname
from tools.datation.ref_parse import parse
from tools.datation.ref_plan import plan_import
from tools.datation.ref_sql import generate

FIXTURES = Path(__file__).parent / "fixtures"
HEADER = "id,company,normalized_name,originated_by,status\n"


@pytest.mark.parametrize("name,display,key", [
    ("GROTRIAN PIANO CO.", "Grotrian Piano Co.", "grotrian"),
    ("GROTRIAN-STEINWEG", "Grotrian-Steinweg", "grotriansteinweg"),
    ("HALLET, DAVIS & CO.", "Hallet, Davis & Co.", "halletanddavis"),
    ("GUNTHER, OTTO", "Otto Gunther", "ottogunther"),
    ("HALE, J. P.", "J. P. Hale", "jphale"),
    ("HALL & CO., WILLIAM", "William Hall & Co.", "williamhall"),
    ("HAMBURGER, KARL", "Karl Hamburger", "karlhamburger"),
    ("HAINES BROS.", "Haines Bros.", "hainesbros"),
    ("BÖSENDORFER", "Bösendorfer", "bosendorfer"),
    ("AL DE LA VON VAN DER LE RIVE", "Al de la von van der le Rive", "aldelavonvanderlerive"),
    ("LUNE & SONS MFG. CO. INC. LTD.", "Lune & Sons Mfg. Co. Inc. Ltd.", "luneandsons"),
    ("PIANO", "Piano", "piano"),
    ("", "", ""),
])
def test_normalization(name, display, key):
    assert display_name(name.split(", ")) == display
    assert match_key(display) == key


def test_keys():
    assert display_name([]) == ""
    assert match_key("Lúna et Cie. Corp.") == "luna"
    assert match_key("Rive Brothers") != match_key("Rive")
    assert match_key("Lune & Son") == "luneandson"
    assert similar("alvix", "alviy") == pytest.approx(.8)


@pytest.fixture
def parsed(tmp_path):
    report = parse(FIXTURES, tmp_path)
    records = [json.loads(line) for line in (tmp_path / "ref_2017_entries.jsonl").read_text().splitlines()]
    return report, {e["entry_id"]: e for e in records}


def test_pages_and_markers(parsed):
    report, entries = parsed
    assert report["pages_read"] == 6 and report["files"] == 2
    assert report["duplicate_pages"][0]["pages"] == ["3", "4"]
    assert len(report["unnumbered_pages"]) == 1
    assert len(entries) == report["entries"] == 22
    assert next(iter(entries)) == "p2-001"
    assert not any(e["raw_name"] in {"FICTIVE NOTICE", "DUPLINA"} for e in entries.values())
    assert report["white_labels"] == 6 and report["lead_markers"] == 1
    assert entries["p4-001"]["lead_marker"] and not entries["p4-001"]["is_white_label"]
    assert all(entries[f"p4-{i:03d}"]["is_white_label"] for i in range(2, 6))


def test_tables(parsed):
    report, entries = parsed
    first = entries["p2-001"]
    assert first["segments"] == ["SÉLÉNIA PIANO CO."]
    assert first["pages"] == ["2", "3"]
    a, b = first["serial_tables"]
    assert a["cells"][0] == {"year": 1843, "serial": "0013", "raw": "1843-0013"}
    assert [c["serial"] for c in b["cells"]] == ["91", "103", "130"]
    assert b["page"] == "3"
    html = entries["p3-001"]["serial_tables"][0]["cells"]
    assert html[1]["serial"] == "021"
    assert html[-1] == {"raw": "1853-1020-04", "unparsed": True}
    assert report["parsed_cells"] == 7 and report["unparsed_cells"] == 9
    assert report["entries_with_tables"] == 3


def test_years_and_relations(parsed):
    _, entries = parsed
    assert entries["p2-001"]["founded_year"] == 1843 and entries["p2-001"]["closed_year"] == 1911
    assert entries["p4-001"]["founded_year"] == 1827 and entries["p4-001"]["closed_year"] == 1893
    assert entries["p10-002"]["founded_year"] == 1872 and entries["p11-004"]["closed_year"] == 1917
    assert entries["p3-001"]["made_by"] == ["Sélénia"]
    assert entries["p3-002"]["is_redirect"] and entries["p3-002"]["see"] == ["Sélénia"]
    assert entries["p3-003"]["serials_see"] == ["Néravie"] and not entries["p3-003"]["is_redirect"]
    assert entries["p10-005"]["made_by"] == ["Nobody"]
    assert entries["p10-006"]["display_name"] == "Péran & Lys"
    assert entries["p11-001"]["see"] == ["Néravie", "Sélénia"]
    assert entries["p11-002"]["serials_see"] == ["Sélénia"] and not entries["p11-002"]["see"]
    assert entries["p11-003"]["made_by"] == ["Péran & Lys"]


def _plan(path, rows="", header=HEADER):
    (path / "db.csv").write_text(header + rows)
    plan_import(path / "ref_2017_entries.jsonl", path / "db.csv", path)
    return json.loads((path / "plan.json").read_text())


def _reviews(path, kind):
    with (path / f"review_{kind}.csv").open() as stream:
        return list(csv.DictReader(stream))


def test_merge_alias_and_links(parsed, tmp_path):
    plan = _plan(tmp_path, "13,Selénia,Selenia,,0\n")
    row, = plan["update"]
    assert row["id"] == 13 and not row["is_white_label"] and row["founded_year"] == 1843
    assert row["source_key"] == "ref_2017:p2-001"
    assert row["entry_ids"] == ["p2-001"] and len(row["serial_tables"]) == 2
    companies = {r["company"] for r in plan["insert"]}
    assert {"Cérilon", "Olvéra (Citébleue)", "Olvéra (Citéverte)", "Arvélis, Pondo & Co."} <= companies
    assert "Lumivard" not in companies and "Mirelune" in companies
    homonyms = _reviews(tmp_path, "homonyms")
    assert len(homonyms) == 3
    assert [r["entry_id"] for r in homonyms if r["reason"] == "marque_blanche_vs_maison"] == ["p10-001"]
    assert {a["alias"] for a in plan["alias"] if a["kind"] == "spelling"} == {"Cérilan", "Cérilen"}
    assert len(plan["alias"]) == 5
    assert len(plan["made_by"]) == 3
    assert {"source_key": "ref_2017:p3-001", "target": row["source_key"]} in plan["made_by"]
    assert {r["target"] for r in _reviews(tmp_path, "relations")} == {"Nobody", "Olvéra", "Junova"}
    assert any(r["company"] == "Arvélis, Pondo & Co." for r in _reviews(tmp_path, "names"))


def test_review_only(parsed, tmp_path):
    rows = "1,Sélénia,Selenia,,0\n2,Selenia Inc.,Selenia Inc.,llm,0\n3,Olvéra,Olvera,,0\n4,Junovi,Junovi,,0\n"
    plan = _plan(tmp_path, rows)
    assert not plan["update"]
    assert not {"selenia", "olvera", "junova"} & {r["match_key"] for r in plan["insert"]}
    reviews = _reviews(tmp_path, "matches")
    ambiguous = [r for r in reviews if r["reason"] == "ambiguous"]
    assert [r["existing_id"] for r in ambiguous] == ["1", "2", "3"]
    assert ambiguous[-1]["entry_ids"].split(",") == ["p10-003", "p10-004"]
    assert any(r["reason"] == "similar" and float(r["score"]) >= .80 for r in reviews)


def test_conflicts_and_limits(tmp_path):
    lines = ["2", "NEOLUNE, Est. 1840. Closed in 1909.", "NEOLUNE INC., Est. 1841. Closed in 1909.",
             "X" * 61, "NEOLUNE CO., See Neolune.", "WELLA, See Neolune.", "WELLA, See Neolune.",
             "VÉLAN, Est. 1420. Discontinued in winter.", "FÉLY, See Neolune and Vélan."]
    (tmp_path / "page-2.json").write_text(json.dumps({"pages": [{"markdown": "\n".join(lines)}]}))
    parse(tmp_path, tmp_path)
    plan = _plan(tmp_path)
    assert len(plan["insert"]) == 2
    row = plan["insert"][0]
    assert row["founded_year"] is None and row["closed_year"] == 1909
    assert len(plan["alias"]) == 3
    assert {r["reason"] for r in _reviews(tmp_path, "names")} == {"founded_year_conflict", "invalid_length_or_key"}
    assert "closed_year_uncertain" in (tmp_path / "ref_2017_entries.jsonl").read_text()


def test_repeatable_and_factual(tmp_path):
    def run():
        parse(FIXTURES, tmp_path)
        _plan(tmp_path, "3,Sélénia,Selenia,,0\n")
        generate(tmp_path / "plan.json", tmp_path)
        return {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    first = run()
    assert first == run()
    assert {name for name in first if name.startswith("review_")} == {
        "review_excluded.csv", "review_homonyms.csv", "review_matches.csv",
        "review_names.csv", "review_relations.csv",
    }
    sql = first["import_ref_manufacturers.sql"].decode()
    for excluded in ("1843-0013", "location_raw", "serial_tables", "FICTIVE NOTICE", "Name used by"):
        assert excluded not in sql
    assert "ON CONFLICT (source_key) WHERE source_key IS NOT NULL DO NOTHING" in sql
    assert "LOCK TABLE manufacturer IN SHARE ROW EXCLUSIVE MODE" in sql
    assert "confirm=oui" in first["rollback_ref_import.sql"].decode()


def test_extended_csv_and_sql_quoting(parsed, tmp_path):
    plan = _plan(tmp_path, '8,Sélénia,Selenia,,0,Loc,XX,1900,"a,b"\n',
                 HEADER.strip() + ",place,country,years_active,notes\n")
    assert len(plan["existing"]["columns"]) == 8
    plan["insert"][0]["company"] = "D'Or $d01$"
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    generate(tmp_path / "plan.json", tmp_path)
    sql = (tmp_path / "import_ref_manufacturers.sql").read_text()
    assert "D''Or" in sql and sql.count("$d01$") == 2
    assert "a,b" not in sql


def test_serial_reference_after_company_abbreviation(tmp_path):
    lines = ["LUNÉOR, See Néravie Co. for additional serial numbers.",
             "RIVURO, See J. L. Solaris. See Filon.", "9"]
    (tmp_path / "page-9.json").write_text(json.dumps({"pages": [{"markdown": "\n".join(lines)}]}))
    parse(tmp_path, tmp_path)
    a, b = [json.loads(line) for line in (tmp_path / "ref_2017_entries.jsonl").read_text().splitlines()]
    assert a["serials_see"] == ["Néravie Co"] and not a["is_redirect"] and not a["see"]
    assert b["is_redirect"] and b["see"] == ["J. L. Solaris", "Filon"]


def _ocr_file(path, name, *pages):
    (path / name).write_text(json.dumps({"pages": [{"markdown": page} for page in pages]}))


@pytest.mark.parametrize("names", [
    ("Avelon Brothers", "AVELON BROS."),
    ("Gebr. Avelon Group", "Bros. Avelon Musical Instruments", "Gebrüder Avelon", "Gebrueder Avelon", "Frères Avelon"),
    ("Rivel & Co.", "RIVEL PIANO CO.", "Rivel and", "Rivel KG"),
    ("Orvain & Fils", "ORVAIN & SONS", "Orvain & Söhne", "Orvain & Soehne"),
    ("Chas. S. Velin", "Charles S. Velin"),
    ("Brødrene Néral", display_name(["NÉRAL", "BRODRENE"])),
    ("Méral & Sohn Musical Instrument", "Méral & Son"),
])
def test_a1_match_keys(names):
    assert len({match_key(name) for name in names}) == 1


def test_plan_uses_a1_keys_for_previous_jsonl(tmp_path):
    _ocr_file(tmp_path, "page-7.json", "AVELON BROTHERS\n7")
    parse(tmp_path, tmp_path)
    entries = tmp_path / "ref_2017_entries.jsonl"
    record = json.loads(entries.read_text())
    record["match_key"] = "avelonbrothers"
    entries.write_text(json.dumps(record) + "\n")
    plan = _plan(tmp_path, "12,Avelon Bros.,Avelon Bros.,,0\n")
    row, = plan["update"]
    assert row["id"] == 12 and row["match_key"] == "avelonbros"


def test_markdown_and_ocr_continuations(tmp_path):
    _ocr_file(tmp_path, "pages-20-24.json",
              "## - **ROCÉL & SONS, ALBIN, Est. 1824.** Then formed a house.\n20",
              "It opened again.\n| 1830-51 |\n* __AURÉVO__ *\n22")
    _ocr_file(tmp_path, "pages-24-25.json", "![croquis](image.png)\n| 1855-78 |\n24",
              "The workshop moved.\n• **VOLIN**\n25")
    _ocr_file(tmp_path, "page-27.json", "The maker had closed.\n| 1860-82 |\n27")
    _ocr_file(tmp_path, "pages-29-30.json", "ZÉRIL\n29",
              "Copied folio.\n29", "| 1880-54 |\n30")
    report = parse(tmp_path, tmp_path)
    assert report["missing_pages"] == [21, 23, 26, 28]
    assert [page["ocr"] for page in report["orphan_continuations"]] == ["page-27.json#0", "pages-29-30.json#2"]
    rows = [json.loads(line) for line in (tmp_path / "ref_2017_entries.jsonl").read_text().splitlines()]
    maker, brand, volin, last = rows
    assert maker["display_name"] == "Albin Rocél & Sons" and maker["founded_year"] == 1824
    assert maker["pages"] == ["20", "22"] and maker["serial_tables"][0]["cells"][0]["serial"] == "51"
    assert brand["display_name"] == "Aurévo" and brand["is_white_label"]
    assert brand["pages"] == ["22", "24", "25"] and brand["serial_tables"][0]["cells"][0]["serial"] == "78"
    assert volin["display_name"] == "Volin" and volin["pages"] == ["25"] and not volin["serial_tables"]
    assert last["pages"] == ["29"] and not last["serial_tables"]


@pytest.mark.parametrize("name,existing,reason,blocks", [
    ("SELENOR", "Sélénor", "marque_blanche_vs_existant", "oui"),
    ("VARELLE", "Varel", "marque_blanche_similaire", "non"),
])
def test_white_label_stays_out_of_existing_rows(tmp_path, name, existing, reason, blocks):
    _ocr_file(tmp_path, "page-7.json", f"{name} ★\nTÉLARO\n7")
    parse(tmp_path, tmp_path)
    plan = _plan(tmp_path, f"12,{existing},{existing},,0\n")
    assert not plan["update"]
    expected = ["Télaro"] if blocks == "oui" else [name.title(), "Télaro"]
    assert [row["company"] for row in plan["insert"]] == expected
    review, = _reviews(tmp_path, "matches")
    assert (review["existing_id"], review["reason"], review["bloque"]) == ("12", reason, blocks)


def test_white_label_redirect_does_not_create_alias_for_existing_name(tmp_path):
    _ocr_file(tmp_path, "page-7.json", "SELENOR ★, See Télaro.\nTÉLARO\n7")
    parse(tmp_path, tmp_path)
    plan = _plan(tmp_path, "12,Sélénor,Selenor,,0\n")
    assert not plan["alias"]
    assert [r["reason"] for r in _reviews(tmp_path, "matches")] == ["marque_blanche_vs_existant"]


@pytest.mark.parametrize("description,kind,targets", [
    ("See Solivane Méril, sold to local schools in 1960.", "see", ["Solivane Méril"]),
    ("Made by Aurivon with names Clarés and Nasril.", "made_by", ["Aurivon"]),
    ("See Célunor Co. for additional serial numbers; workshop closed.", "serials_see", ["Célunor Co"]),
    ("Made by A. St. Nolven Mfg. Co. and later joined by Verdan.", "made_by", ["A. St. Nolven Mfg. Co"]),
    ("See Valférin Inc. or Dorlane Bros.", "see", ["Valférin Inc", "Dorlane Bros"]),
    ("See Orvel and Avéline Ltd. See Alviren.", "see", ["Orvel", "Avéline Ltd", "Alviren"]),
    ("See Célunor and fils.", "see", ["Célunor and fils"]),
    ("Made by Orvéra in Port Érival.", "made_by", ["Orvéra"]),
    ("Made by Orvéra in 1873.", "made_by", ["Orvéra"]),
    ("Made by Orvéra in this case.", "made_by", ["Orvéra in this case"]),
    *[(f"See Orvéra{clause}.", "see", ["Orvéra"]) for clause in (
        " (at the workshop)", " sold overseas", " for their catalogue", " until 1901",
        " after the closure", " from Port Érival", " who later retired", " which later closed",
    )],
])
def test_relation_targets_end_at_qualifying_text(tmp_path, description, kind, targets):
    _ocr_file(tmp_path, "page-7.json", f"VIRELA, {description}\n7")
    parse(tmp_path, tmp_path)
    entry = json.loads((tmp_path / "ref_2017_entries.jsonl").read_text())
    assert entry[kind] == targets


def test_reference_to_the_book_is_not_a_manufacturer_relation(tmp_path):
    _ocr_file(tmp_path, "page-7.json",
              "VIRELA, See Lino's story on #1 Aurivon in back pages of this Archive des manufactures.\n7")
    parse(tmp_path, tmp_path)
    entry = json.loads((tmp_path / "ref_2017_entries.jsonl").read_text())
    assert not entry["see"] and not entry["is_redirect"]
    assert "Archive des manufactures" not in repr(entry)


def test_surname_and_reduced_similarity_reviews(tmp_path):
    _ocr_file(tmp_path, "page-7.json", "FÉRAC\nAVÉLON & SON\nLYNA & SONS\nGEVEL & SONS\n7")
    parse(tmp_path, tmp_path)
    plan = _plan(tmp_path, "1,Léon Férac,Leon Ferac,,0\n2,Canélon & Sons,Canelon & Sons,,0\n"
                           "3,Lyno & Sons,Lyno & Sons,,0\n4,Gavel & Son,Gavel & Son,,0\n")
    reviews = _reviews(tmp_path, "matches")
    assert [(r["existing_id"], r["reason"]) for r in reviews] == [("1", "meme_nom_de_famille"), ("4", "similar")]
    assert float(reviews[-1]["score"]) == pytest.approx(.8)
    assert not plan["update"]
    assert {row["company"] for row in plan["insert"]} == {"Avélon & Son", "Lyna & Sons"}


@pytest.mark.parametrize("heading,existing,blocks", [
    ("PRADEL", "Lucien Pradel", True),
    ("PRADEL, LOUIS", "L. Pradel", True),
    ("PRADEL, M.", "L. Pradel", False),
    ("PRADEL PIANO & ORGAN CO.", "L. Pradel", False),
])
def test_surname_needs_a_bare_surname_or_matching_initial(tmp_path, heading, existing, blocks):
    _ocr_file(tmp_path, "page-7.json", f"{heading}\n7")
    parse(tmp_path, tmp_path)
    plan = _plan(tmp_path, f"12,{existing},{existing},,0\n")
    assert not plan["update"]
    reviews = _reviews(tmp_path, "matches")
    if blocks:
        review, = reviews
        assert review["reason"] == "meme_nom_de_famille" and review["bloque"] == "oui"
        assert not plan["insert"]
    else:
        assert not reviews
        assert len(plan["insert"]) == 1


def test_instrument_terms_cannot_be_surnames(tmp_path):
    _ocr_file(tmp_path, "page-7.json", "ALVINE ORGAN\nBÉRION ORGAN\nCALVEAU ORGAN\n7")
    parse(tmp_path, tmp_path)
    plan = _plan(tmp_path, "12,Sélénor Piano & Organ Company,Selenor Piano & Organ Company,,0\n")
    assert not _reviews(tmp_path, "matches")
    assert not plan["insert"] and not plan["update"]
    assert len(_reviews(tmp_path, "excluded")) == 3
    assert surname(match_words("Sélénor Piano & Organ Company")) == "selenor"
    assert surname(match_words("American Electric Organ Company")) is None
    assert match_key("Sélénor Piano & Organ Company") == "selenorpianoandorgan"


@pytest.mark.parametrize("heading,motif", [
    ("TAVEL REED ORGAN CO.", "orgue"),
    ("TAVEL ORGELBAU", "orgue"),
    ("TAVEL HARMONIUMS", "orgue"),
    ("TAVEL MELODEONS", "orgue"),
    ("TAVEL HARPSICHORDS", "clavecin"),
    ("TAVEL CLAVICHORD", "clavecin"),
    ("TAVEL VIRGINALS", "clavecin"),
    ("TAVEL ORCHESTRIONS", "orchestrion"),
])
def test_excluded_instruments_mark_serial_tables_and_existing_matches(tmp_path, heading, motif):
    _ocr_file(tmp_path, "page-7.json", f"{heading}\n| 1843-0013 |\n7")
    parse(tmp_path, tmp_path)
    entry = json.loads((tmp_path / "ref_2017_entries.jsonl").read_text())
    assert entry["excluded"] == motif
    table, = entry["serial_tables"]
    assert table["excluded"] == motif and table["cells"][0]["serial"] == "0013"
    plan = _plan(tmp_path, f"12,{heading},{heading},,0\n")
    assert not any(plan[key] for key in ("insert", "update", "alias", "made_by"))
    direct, existing = _reviews(tmp_path, "excluded")
    assert list(direct) == ["entry_id", "display_name", "motif", "extrait", "preuve"]
    assert direct["motif"] == motif and direct["extrait"].startswith("nom : ")
    assert existing["motif"] == f"{motif}_existant" and existing["extrait"].startswith("Fiche 12")
    assert direct["preuve"] == existing["preuve"] == heading


def test_mixed_and_piano_instruments_stay_eligible(tmp_path):
    _ocr_file(tmp_path, "page-7.json", "VAREL PIANO & ORGAN CO.\n"
              "AMBRE, The workshop made pianos and organs.\n"
              "BÉRINE HARPSICHORD & SPINET\nCALVEL FORTÉPIANO\n"
              "DORNÉ, The workshop made only orchestrions.\n| 1840-21 |\n7")
    parse(tmp_path, tmp_path)
    plan = _plan(tmp_path)
    assert {row["company"] for row in plan["insert"]} == {
        "Varel Piano & Organ Co.", "Ambre", "Bérine Harpsichord & Spinet", "Calvel Fortépiano", "Dorné",
    }
    assert not _reviews(tmp_path, "excluded")


def test_excludes_organ_targets_and_keeps_other_relations(tmp_path):
    _ocr_file(tmp_path, "page-7.json", "NÉRAVIE ★ made by Sélénor Organ Co.\n| 1840-21 |\n"
              "ALVINE, See Bélion.\nBÉLION, See Sélénor Organ Co.\n"
              "CÉRILON, See Sélénor Organ Co. or Varel Piano & Organ Co.\n"
              "DORVAN, Made by Sélénor Organ Co. or Varel Piano & Organ Co.\n"
              "ESVAR, See Sélénor Organ Co. for serial numbers.\n"
              "SÉLÉNOR ORGAN CO.\nVAREL PIANO & ORGAN CO.\n7")
    parse(tmp_path, tmp_path)
    lines = (tmp_path / "ref_2017_entries.jsonl").read_text().splitlines()
    records = {row["display_name"]: row for row in map(json.loads, lines)}
    assert records["Néravie"]["serial_tables"][0]["excluded"] == "orgue"
    plan = _plan(tmp_path)
    assert {row["company"] for row in plan["insert"]} == {"Dorvan", "Esvar", "Varel Piano & Organ Co."}
    assert [row["alias"] for row in plan["alias"]] == ["Cérilon"]
    varel = next(row["source_key"] for row in plan["insert"] if row["company"].startswith("Varel"))
    relation, = plan["made_by"]
    assert relation["target"] == varel
    assert next(row for row in plan["insert"] if row["company"] == "Esvar")["serials_see"] == []
    assert {row["display_name"]: row["motif"] for row in _reviews(tmp_path, "excluded")} == {
        "Néravie": "orgue_cible", "Alvine": "orgue_cible", "Bélion": "orgue_cible", "Sélénor Organ Co.": "orgue",
    }


def test_serial_table_protects_against_text_only_exclusion(tmp_path):
    _ocr_file(tmp_path, "page-7.json", "ALVINE, A former associate started building organs on his own.\n"
              "| 1865-14 |\n7")
    parse(tmp_path, tmp_path)
    entry = json.loads((tmp_path / "ref_2017_entries.jsonl").read_text())
    assert "excluded" not in entry and "excluded" not in entry["serial_tables"][0]
    row, = _plan(tmp_path)["insert"]
    assert row["company"] == "Alvine" and row["serial_tables"] == [[entry["entry_id"], 0]]
    assert not _reviews(tmp_path, "excluded")


@pytest.mark.parametrize("text,motif", [
    ("Also made organs.", "orgue"),
    ("Also built reed organs.", "orgue"),
    ("Also organs.", "orgue"),
    ("Organs and pianos were made there.", "orgue"),
    ("Also made harpsichords.", "clavecin"),
    ("Also built clavichords.", "clavecin"),
    ("Also virginals.", "clavecin"),
    ("Also built orchestrions.", "orchestrion"),
])
def test_secondary_activity_is_mixed(tmp_path, text, motif):
    _ocr_file(tmp_path, "page-7.json", f"ALVINE, {text}\n7")
    parse(tmp_path, tmp_path)
    entry = json.loads((tmp_path / "ref_2017_entries.jsonl").read_text())
    assert entry["instrument_scope"]["motif"] == motif and entry["instrument_scope"]["mixte"]
    assert _plan(tmp_path)["insert"][0]["company"] == "Alvine"
    assert not _reviews(tmp_path, "excluded")


def test_introductory_instrument_exclusion_records_the_ocr_evidence(tmp_path):
    long_intro = "The original workshop " * 11 + "built orchestrions."
    late_text = "It opened here. " + "The workshop moved into a larger space. " * 5 + "An associate built organs."
    _ocr_file(tmp_path, "page-7.json", "\n".join([
        "ALVINE, Reed organs, see Varel Piano Co.",
        "BÉRION, Est. 1883. Harpsichords were made here.",
        f"CALVEAU, {long_intro}",
        f"DORVAN, {late_text}",
        "7",
    ]))
    parse(tmp_path, tmp_path)
    row, = _plan(tmp_path)["insert"]
    assert row["company"] == "Dorvan"
    reed, harpsichord, orchestrion = _reviews(tmp_path, "excluded")
    assert reed["preuve"] == "Reed organs, see Varel Piano Co."
    assert harpsichord["preuve"] == "Est. 1883. Harpsichords were made here."
    assert "orchestrions" in orchestrion["preuve"] and len(orchestrion["preuve"]) <= 200


@pytest.mark.parametrize("date", ["", " Circa 1870."])
def test_adjacent_organ_heading_does_not_inherit_the_white_label(tmp_path, date):
    _ocr_file(tmp_path, "page-7.json", f"SÉLÉNOR ★\n\nSÉLÉNOR ORGAN CO.{date}\n7")
    parse(tmp_path, tmp_path)
    row, = _plan(tmp_path)["insert"]
    assert row["company"] == "Sélénor" and row["is_white_label"]
    review, = _reviews(tmp_path, "excluded")
    assert review["display_name"] == "Sélénor Organ Co." and review["extrait"] == "nom : Organ"


def test_organ_exclusion_does_not_block_an_eligible_entry_with_the_same_key(tmp_path):
    _ocr_file(tmp_path, "page-7.json", "VAREL CO., Reed organs.\nVAREL, The maker built pianos.\n7")
    parse(tmp_path, tmp_path)
    plan = _plan(tmp_path, "12,Varel,Varel,,0\n")
    row, = plan["update"]
    assert row["id"] == 12 and row["entry_ids"] == ["p7-002"]
    assert {review["entry_id"] for review in _reviews(tmp_path, "excluded")} == {"p7-001"}


def test_a_serial_number_reference_alone_does_not_exclude_a_white_label(tmp_path):
    _ocr_file(tmp_path, "page-7.json", "NÉRAVIE ★, See Sélénor Organ Co. for serial numbers.\n"
              "SÉLÉNOR ORGAN CO.\n7")
    parse(tmp_path, tmp_path)
    row, = _plan(tmp_path)["insert"]
    assert row["company"] == "Néravie" and row["is_white_label"]
    review, = _reviews(tmp_path, "excluded")
    assert review["display_name"] == "Sélénor Organ Co."


def test_truncated_names_are_only_reviewed(tmp_path):
    _ocr_file(tmp_path, "page-7.json", "ALVINE &\nBÉRION AND\nCALVEAU, ARNO,\nDENARE DE\n"
              "ELVION THE\nFALÉNOR -\nGALVORE /\nHÉLAVIN\n7")
    report = parse(tmp_path, tmp_path)
    plan = _plan(tmp_path)
    reviews = _reviews(tmp_path, "names")
    assert len(reviews) == report["name_reviews"] == 7
    assert {row["reason"] for row in reviews} == {"tronque"}
    assert {row["company"] for row in reviews} == {
        "Alvine &", "Bérion And", "Arno Calveau,", "Denare De", "Elvion The", "Falénor -", "Galvore /",
    }
    assert [row["company"] for row in plan["insert"]] == ["Hélavin"]
