"""Validation des décisions et des prévisions sur des données fictives."""
import csv

import pytest

from tools.datation.merge_candidates import FIELDS
from tools.datation.merge_sql import _expected_counts, _years, decisions, generate, plan_pairs


def _decision(dup=71, company="A. Orvale", decision="fusion"):
    return dict(dup_id=str(dup), dup_company=company, hist_id="70", hist_company="Orvale", decision=decision)


def _csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _manufacturer(i, name, created=True, **extra):
    return dict(id=str(i), company=name, originated_by="ref_2017" if created else "",
                founded_year="", closed_year="", years_active="", made_by_id="") | extra


def test_no_sql_without_positive_decision(tmp_path):
    reviewed = _csv(tmp_path / "decisions.csv", [_decision(decision="non"), _decision(72, decision="")])
    with pytest.raises(ValueError, match="Aucune décision"):
        generate(None, None, None, None, reviewed, tmp_path)
    assert not list(tmp_path.glob("*.sql"))


@pytest.mark.parametrize("decision", ["oui", "Fusion", "fusion_probable", " fusion "])
def test_reject_unknown_decision(tmp_path, decision):
    with pytest.raises(ValueError, match="Décision invalide"):
        decisions(_csv(tmp_path / "decisions.csv", [_decision(decision=decision)]))


def test_reject_ambiguous_decision(tmp_path):
    rows = [_decision(), _decision() | {"hist_id": "73", "hist_company": "Autre"}]
    with pytest.raises(ValueError, match="Plusieurs décisions"):
        decisions(_csv(tmp_path / "decisions.csv", rows))


def test_first_numbered_duplicate_supplies_the_only_series():
    pairs = {71: _decision(), 72: _decision(72, "B. Orvale")}
    rows = [_manufacturer(70, "Orvale", False), _manufacturer(71, "A. Orvale", founded_year="2057"),
            _manufacturer(72, "B. Orvale", founded_year="2058"), _manufacturer(73, "Tiers", made_by_id="72")]
    serials = [dict(id=str(n), manufacturer_id=str(n), source="ref_2017") for n in pairs]
    aliases = [dict(manufacturer_id="71", match_key="aorvale")]
    facts = [dict(manufacturer_id=str(n), field="place", source="aps") for n in pairs]
    exports = (rows, aliases, serials, facts)
    plan, scope = plan_pairs(pairs, *exports)
    assert scope == [70, 71, 72, 73]
    assert [p["archive"] for p in plan] == [False, True]
    assert [p["add_name"] for p in plan] == [False, True]
    assert [p["allow_start"] for p in plan] == [True, False]
    assert [p["kept_facts"] for p in plan] == [1, 0]
    assert _expected_counts(plan, exports) == [1, 1, 2, 1]


def test_wrong_owner_and_historical_serial_are_refused():
    rows = [_manufacturer(70, "Orvale", False), _manufacturer(71, "A. Orvale")]
    with pytest.raises(ValueError, match="nom incompatible"):
        plan_pairs({71: _decision(company="Autre")}, rows, [], [], [])
    with pytest.raises(ValueError, match="numéro historique"):
        plan_pairs({71: _decision()}, rows, [], [dict(id="1", manufacturer_id="71", source="")], [])


@pytest.mark.parametrize("period,start,end,expected", [
    ("2057–2081", "2059", "2079", (True, True)),
    ("2057-2081", "2060", "2078", (False, False)),
    ("2057–present", "2057", "2081", (True, False)),
    ("2057 - ?", "2057", "2081", (True, False)),
    ("2057–", "2057", "2081", (True, False)),
    ("", "2081", "2057", (False, False)),
])
def test_date_coherence(period, start, end, expected):
    hist = _manufacturer(70, "Orvale", False, years_active=period)
    dup = _manufacturer(71, "A. Orvale", founded_year=start, closed_year=end)
    assert _years(hist, dup) == expected
