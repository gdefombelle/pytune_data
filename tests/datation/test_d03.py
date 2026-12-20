"""D03, données entièrement synthétiques, sans réseau ni base."""
import csv
import json

import pytest

from tools.datation import serial_plan as plan, serial_sql


def _point(year, serial, table=0):
    return plan.Point(year, str(serial), "folio-test", ("orvale", table))


def test_longest_increasing_run_rejects_spike_not_following_points():
    points = [_point(2054, 800000104), _point(2052, 899999999), _point(2051, 800000101),
              _point(2053, 800000103)]
    kept, review = plan.clean(points)
    assert kept == [points[2], points[3], points[0]]
    assert review == [(points[1], "non_monotone")]


def test_equal_number_and_tied_subsequences_prefer_earlier_year():
    points = [_point(2050 + i, 810000000 + n) for i, n in enumerate((1, 3, 2, 4, 4))]
    kept, review = plan.clean(points)
    assert kept == [points[0], points[1], points[3]]
    assert review == [(points[2], "non_monotone"), (points[4], "non_monotone")]


def test_duplicate_year_excludes_all_different_values_and_keeps_one_exact_pair():
    points = [_point(2050, "0820000001"), _point(2050, 820000001),
              _point(2051, 820000002), _point(2051, 820000003)]
    kept, review = plan.clean(points)
    assert kept == points[:1]
    assert review == [(points[1], "doublon"), (points[2], "annee_double"), (points[3], "annee_double")]


@pytest.mark.parametrize("year,number", [(2051, 830000007), (2053, 830000002)])
def test_overlapping_year_or_serial_ranges_block_manufacturer(year, number):
    points = [_point(2050, 830000001), _point(2052, 830000005), _point(year, number, table=1)]
    kept, review = plan.clean(points)
    assert kept == []
    assert review == [(point, "tableaux_multiples") for point in points]


def test_disjoint_tables_can_follow_one_another():
    points = [_point(2050, 830000001), _point(2053, 830000007, table=1)]
    assert plan.clean(points[::-1]) == (points, [])


@pytest.mark.parametrize("serial,reason", [
    ("FX000011", "numero_alphanumerique"), ("0" * 51, "numero_trop_long"),
    ("0", "numero_invalide"), ("3.5", "numero_invalide"), ("9" * 10, "hors_entier"),
    ("0" * 49 + "1", None),
])
def test_serial_validation(serial, reason):
    assert plan.invalid_reason(serial) == reason


def test_service_bounds_and_previous_number():
    history = [(840000201, 2056), (840000001, 2052), (840000101, 2054)]
    assert plan.estimate(history, 840000000, 2060) == (None, "anterieur")
    assert plan.estimate(history, 840000101, 2060) == (2054, "borne")
    assert plan.estimate(history, 840000200, 2060) == (2054, "borne")
    assert plan.estimate(history, 840000201, 2060) == (2056, "borne")


def test_service_extrapolates_from_last_five_by_year_and_caps():
    history = [(850000001, 2040)] + [(850010001 + 100 * i, 2050 + i) for i in range(5)]
    assert plan.estimate(history, 850010551, 2060) == (2056, "extrapolation")
    assert plan.estimate(history, 850019999, 2055) == (2060, "extrapolation")
    assert plan.estimate(history, 850019999, 2080) == (2069, "extrapolation")
    assert plan.estimate(history[:1], 850010001, 2060) == (None, "posterieur")
    assert plan.estimate([(850000002, 2050), (850000001, 2051)], 850000003, 2060) == (None, "posterieur")


def _entry(ref, cells, **extra):
    return dict(entry_id=ref, serial_tables=[dict(page="test", cells=[
        dict(year=year, serial=str(number)) for year, number in cells])], **extra)


@pytest.fixture()
def inputs(tmp_path):
    paths = {k: tmp_path / k for k in plan.INPUTS}
    paths["existing"].write_text("id,company,source_key\n1,Orvale,ref_2017:a\n2,Mérave,ref_2017:b\n")
    paths["serials"].write_text(",".join(plan.HISTORICAL) + "\n"
                                f"1,2,FX860000001,{plan.CUTOFF},,0,860000001\n"
                                f"2,2,860000005,{plan.CUTOFF + 1},,0,860000005\n")
    paths["plan"].write_text(json.dumps(dict(
        insert=[dict(source_key="ref_2017:a", entry_ids=["a", "joint", "b"])], update=[])))
    entries = [
        _entry("joint", [(plan.CUTOFF, 870000001), (plan.CUTOFF + 1, 870000002)]),
        _entry("b", [(plan.CUTOFF, 860000002), (plan.CUTOFF + 1, 860000004)]),
        _entry("absent", [(2050, 880000009)]),
        _entry("exclusion", [(2050, 880000010)], excluded="instrument"),
    ]
    paths["entries"].write_text("".join(json.dumps(r) + "\n" for r in entries))
    return paths


def test_merged_entry_main_owner_priority_and_existing_manufacturer(inputs):
    report, inserts, _, details, summaries = plan.prepare(**inputs, current_year=2060)
    assert report["comptes"]["regroupes"] == 2
    assert report["comptes"]["exclus"] == report["comptes"]["sans_fabricant"] == 1
    assert [r["manufacturer_id"] for r in inserts] == [1, 1]
    assert [r["internal_only"] for r in inserts] == [False, True]
    assert all(r["source_ref"] == "test" for r in inserts)
    assert len(details) == 1 and details[0][-2:] == (0, "borne")
    summary, = summaries
    assert summary["manufacturer_id"] == 2 and summary["couples"] == 2
    assert summary["part_moins_un_an"] == 0.5 and summary["part_un_an_inclus"] == 1
    assert summary["ecart_max"] == 1


def test_reviews_mask_internal_points_and_report_letters(inputs, tmp_path):
    with inputs["entries"].open("a") as stream:
        stream.write(json.dumps(_entry("a", [(2051, "FX880000012"), (2052, 890000021),
                                              (2052, 890000022)])) + "\n")
    out = tmp_path / "out"
    plan.generate(**inputs, out=out)
    with (out / "review_serials.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert {r["motif"] for r in rows} == {"numero_alphanumerique", "annee_double"}
    assert sum(int(r["couples"]) for r in rows) == 3
    assert all(not r["serial_number"] and not r["year"] for r in rows)
    for path in out.iterdir():
        assert all(secret not in path.read_text() for secret in ("860000004", "870000002", "880000012", "890000021"))


def test_sql_refuses_changed_inputs_and_modified_counts(inputs, tmp_path):
    out = tmp_path / "out"
    plan.generate(**inputs, out=out)
    file = out / "serial_plan.json"
    serial_sql.generate(file, out)
    for action in ("verify", "rollback"):
        assert "870000002" not in (out / f"{action}_serials.sql").read_text()
    edited = json.loads(file.read_text())
    edited["comptes"]["inserts"] += 1
    file.write_text(json.dumps(edited))
    with pytest.raises(ValueError, match="incohérent"):
        serial_sql.generate(file, out)
    inputs["entries"].write_text("")
    with pytest.raises(ValueError, match="modifiées"):
        serial_sql.generate(file, out)
