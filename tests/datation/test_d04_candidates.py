"""Cas D04 entièrement synthétiques, sans accès à la base."""
import csv

import pytest

from tools.datation.merge_candidates import FIELDS, SOURCE, candidate_name, candidates, generate, read_exports


def _manufacturer(i, name, *, created=False, made_by=""):
    return dict(id=str(i), company=name, originated_by=SOURCE if created else "", made_by_id=made_by)


def _alias(i, name, source=SOURCE):
    return dict(manufacturer_id=str(i), alias=name, match_key="", source=source)


@pytest.mark.parametrize("name,rule", [
    ("L. Évran", "prenom"),
    ("Chas. W. Évran", "prenom"),
    ("Jno. Évran", "prenom"),
    ("Ed. Évran", "prenom"),
    ("Carl Évran", "prenom"),
    ("Évran & Sons", "suffixe"),
    ("Évran Piano Co.", "suffixe"),
    ("Évran Mfg Co.", "suffixe"),
    ("Évran America Corp.", "suffixe"),
    ("Évran Co. of New York, Inc.", "suffixe"),
    ("Wm. Évran & Bro.", "prenom_suffixe"),
    ("John Évran & Son", "prenom_suffixe"),
])
def test_name_rules(name, rule):
    rows = [_manufacturer(1, "Evran"), _manufacturer(2, name, created=True)]
    pair, = candidates(rows, [], [], [])
    assert pair["regle"] == rule
    assert (pair["dup_id"], pair["hist_id"]) == ("2", "1")
    assert pair["proposition"] == "fusion_probable"
    assert pair["decision"] == pair["accord_numeros"] == ""


def test_distinct_companies_and_aliases_outside_source_are_not_candidates():
    rows = [_manufacturer(1, "Orvale"), _manufacturer(2, "Orvale & Céran", created=True),
            _manufacturer(3, "Céran-Orvale", created=True), _manufacturer(4, "J. Orvale")]
    assert not candidates(rows, [_alias(2, "Orvale", "autre")], [], [])


def test_d01_alias_is_for_review_only_and_pairs_are_unique():
    rows = [_manufacturer(1, "Orvale"), _manufacturer(2, "Léria", created=True)]
    pair, = candidates(rows, [_alias(2, "Orvale"), _alias(2, "Orvale Piano Co.")], [], [])
    assert (pair["regle"], pair["proposition"], pair["decision"]) == ("alias", "a_examiner", "")
    assert pair["dup_alias"] == 2


def test_multiple_historical_targets_have_no_proposal():
    rows = [_manufacturer(1, "Orvale"), _manufacturer(2, "Mérane"),
            _manufacturer(3, "J. Orvale", created=True)]
    pairs = candidates(rows, [_alias(3, "Merane")], [], [])
    assert [row["hist_id"] for row in pairs] == ["1", "2"]
    assert all(r["regle"] == "ambigu" and r["proposition"] == r["decision"] == "" for r in pairs)


def test_counts_order_and_agreement_include_non_comparable_points():
    rows = [_manufacturer(1, "Orvale"), _manufacturer(2, "C. Orvale", created=True),
            _manufacturer(3, "E. Orvale", created=True), _manufacturer(4, "A. Orvale", created=True),
            _manufacturer(5, "Léria", made_by="2")]
    serials = [dict(manufacturer_id=owner, serial_number_int=str(number), year=str(year))
               for owner, number, year in (("1", 830000001, 2070), ("1", 830000007, 2078),
                                           ("2", 830000000, 2069), ("2", 830000003, 2071),
                                           ("2", 830000006, 2073), ("2", 830000007, 2078))]
    pairs = candidates(rows, [_alias(2, "Orvale")], serials, [dict(manufacturer_id="2")])
    assert [pair["dup_id"] for pair in pairs] == ["2", "4", "3"]
    pair = pairs[0]
    assert pair["regle"] == "prenom"
    assert pair["dup_numeros"] == 4 and pair["hist_numeros"] == 2
    assert pair["accord_numeros"] == "0.500000"
    assert pair["dup_faits"] == pair["dup_alias"] == pair["liens_vers_dup"] == 1
    assert pairs[1]["accord_numeros"] == ""


def test_missing_numeric_values_do_not_feed_the_lookup():
    rows = [_manufacturer(1, "Orvale"), _manufacturer(2, "C. Orvale", created=True)]
    serials = [dict(manufacturer_id=owner, serial_number_int=number, year=year)
               for owner in ("1", "2")
               for number, year in (("", "2077"), ("840000001", ""), ("840000002", "2078"))]
    pair, = candidates(rows, [], serials, [])
    assert pair["dup_numeros"] == pair["hist_numeros"] == 3
    assert pair["accord_numeros"] == "0.333333"


def test_csv_header_no_reference_data_and_no_decision_overwrite(tmp_path):
    files = [tmp_path / name for name in ("manufacturer", "aliases", "serials", "facts")]
    files[0].write_text("id,company,originated_by,made_by_id\n1,Orvale,,\n2,J. Orvale (2077),ref_2017,\n")
    files[1].write_text("id,manufacturer_id,alias,match_key,source\n1,2,Orvale,orvale,ref_2017\n")
    files[2].write_text("id,manufacturer_id,serial_number_int,year\n1,2,850000077,2077\n")
    files[3].write_text("id,manufacturer_id\n")
    assert read_exports(*files)[0][1]["company"] == "J. Orvale (2077)"
    generate(*files, out=tmp_path)
    path = tmp_path / "fusion_candidates.csv"
    assert "2077" not in path.read_text() and "850000077" not in path.read_text()
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        assert tuple(reader.fieldnames) == FIELDS
        row, = reader
    assert row["dup_company"] == candidate_name("J. Orvale (2077)")
    assert row["decision"] == ""
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerow(row | {"decision": "non"})
    with pytest.raises(ValueError, match="décisions"):
        generate(*files, out=tmp_path)
