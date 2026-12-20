import csv
import json

import pytest

from tools.datation.facts_notes import generated_notes
from tools.datation.facts_sql import _REQUIRED, _candidate, _select, generate


def _row(period, **existing):
    return dict.fromkeys(_REQUIRED, "") | {
        "id": "1", "company": "Maison Orvale", "source_key": "ref_2017:1",
        "created_at": "2000-01-01 00:00:00+00", "years_active": period, **existing,
    }


def _plan(row, *, aps=None, ref=None):
    candidates = [_candidate(1, field, value, source, None)
                  for source, fields in (("aps", aps), ("ref_2017", ref))
                  for field, value in (fields or {}).items()]
    facts, conflicts = _select([row], candidates)
    applied = {fact["field"]: fact["value"] for fact in facts if fact["apply"]}
    assert all(c[2] == "contredit_years_active" for c in conflicts)
    notes = generated_notes([row], facts, {})
    return applied, {c[1] for c in conflicts}, notes[0]["value"] if notes else None


def test_wrong_foundation_in_review_and_final_note(tmp_path):
    existing = tmp_path / "existing.csv"
    with existing.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=_REQUIRED)
        writer.writeheader()
        writer.writerow(_row("1857–present"))
    ref = tmp_path / "ref.json"
    ref.write_text(json.dumps([{"source_key": "ref_2017:1", "fields": {"founded_year": 1887}}]))
    report = generate(existing, ref, None, tmp_path)
    assert report["applications"]["historiques"] == {"notes": 1}
    with (tmp_path / "review_conflicts.csv").open(newline="") as stream:
        conflict, = csv.DictReader(stream)
    assert conflict == dict(manufacturer_id="1", field="founded_year", motif="contredit_years_active",
                            source="ref_2017", valeurs="1887 / 1857–present")
    note, = json.loads((tmp_path / "generated_notes.json").read_text())
    assert note["value"] == "[facts] Founded 1857."


@pytest.mark.parametrize("period", ["1885–present", "1885-PRESENT", "1885–", "1885 - ", "1885-?", "1885 – ?"])
def test_open_period_blocks_closure_and_flag(period):
    applied, review, note = _plan(_row(period), aps=dict(closed_year=2015, permanently_closed=True))
    assert not applied
    assert review == {"closed_year", "permanently_closed"}
    assert note == "[facts] Founded 1885."


@pytest.mark.parametrize("flag", ["false", "true"])
def test_open_period_hides_existing_closure_without_changing_it(flag):
    row = _row("1885–present", closed_year="2015", permanently_closed=flag)
    applied, review, note = _plan(row, aps=dict(founded_year=1897), ref=dict(closed_year=2015))
    assert not applied and review == {"founded_year"}
    assert note == "[facts] Founded 1885."
    assert row["closed_year"] == "2015" and row["permanently_closed"] == flag


@pytest.mark.parametrize("period", ["1884–1942", "1884 - 1942", "–1942", "", "période inconnue", "1909", "-"])
def test_matching_end_or_no_recognized_period(period):
    applied, review, note = _plan(_row(period), aps=dict(closed_year=1942, permanently_closed=True))
    assert applied == {"closed_year": "1942", "permanently_closed": "true"}
    assert not review and "Closed 1942." in note


@pytest.mark.parametrize("delta", [-2, 2])
def test_tolerance_is_inclusive_and_applied_dates_take_precedence(delta):
    applied, review, note = _plan(_row("1884–1942"), aps=dict(founded_year=1884 + delta, closed_year=1942 + delta))
    assert applied == {"founded_year": str(1884 + delta), "closed_year": str(1942 + delta)}
    assert not review and note == f"[facts] Founded {1884 + delta}. Closed {1942 + delta}."


def test_rejected_end_also_blocks_derived_flag():
    applied, review, note = _plan(_row("1884-1942"), aps=dict(closed_year=1945, permanently_closed=True))
    assert not applied and review == {"closed_year", "permanently_closed"}
    assert note == "[facts] Founded 1884."


def test_check_the_closure_source_even_if_year_is_already_filled():
    applied, review, note = _plan(_row("1884-1942", closed_year="1942"),
                                  aps=dict(closed_year=1939, permanently_closed=True))
    assert not applied and review == {"permanently_closed"}
    assert note == "[facts] Founded 1884. Closed 1942."


def test_same_batch_disagreement_does_not_leak_into_note():
    applied, review, note = _plan(_row(""), ref=dict(years_active="1857–present"),
                                  aps=dict(founded_year=1887, place="Orvale"))
    assert applied == {"place": "Orvale"}
    assert review == {"founded_year", "years_active"}
    assert note == "[facts] Based in Orvale."


def test_same_batch_agreement_within_tolerance():
    applied, review, note = _plan(_row(""), ref=dict(years_active="1857–present"), aps=dict(founded_year=1859))
    assert applied == {"years_active": "1857–present", "founded_year": "1859"}
    assert not review and note == "[facts] Founded 1859."


def test_period_in_batch_conflicts_with_existing_year():
    applied, review, note = _plan(_row("", founded_year="1875"), aps=dict(years_active="1836–present"))
    assert not applied and review == {"years_active"}
    assert note == "[facts] Founded 1875."


def test_open_period_in_batch_cannot_coexist_with_a_closure():
    applied, review, note = _plan(_row(""), ref=dict(years_active="1885–present"),
                                  aps=dict(closed_year=2015, permanently_closed=True))
    assert not applied and review == {"years_active", "closed_year", "permanently_closed"}
    assert note is None


def test_period_alone_in_batch_supplies_note_start():
    applied, review, note = _plan(_row(""), aps=dict(years_active="1885–present"))
    assert applied == {"years_active": "1885–present"} and not review
    assert note == "[facts] Founded 1885."
