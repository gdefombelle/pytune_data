import csv
import json

import pytest

from tools.datation.aps_extract import extract as extract_aps, match_pages
from tools.datation.aps_fetch import fetch
from tools.datation.facts_notes import company_note, generated_notes
from tools.datation.facts_sql import _REQUIRED, generate, read_existing
from tools.datation.ref_facts import location, years_active


@pytest.mark.parametrize("raw,expected", [
    ("Chicago, Ill., grand piano LY28173, no date", ("Chicago, IL", "US")),
    ("Phila.", ("Philadelphia, PA", "US")), ("England, London", ("London", "UK")),
    ("145 Grand, New York", ("New York, NY", "US")), ("Wm", (None, None)),
    ("N", (None, None)), ("145 Grand", (None, None)), ("LY28173", (None, None)),
    ("", (None, None)), ("N. Y.", (None, "US")), ("Mass.", (None, "US")),
    ("Calif", (None, "US")), ("Boston, Mass.", ("Boston, MA", "US")),
    ("Brooklyn, N. Y.", ("Brooklyn, NY", "US")), ("St. Louis, Mo.", ("St. Louis, MO", "US")),
    ("Los Angeles, Calif", ("Los Angeles, CA", "US")), ("Cincinnati, Ohio", ("Cincinnati, OH", "US")),
    ("Newark, NJ", ("Newark, NJ", "US")), ("Paris, France", ("Paris", "France")),
    ("Vienne, Autriche", ("Vienna", "Austria")), ("Allemagne, Leipzig", ("Leipzig", "Germany")),
    ("München, Deutschland", ("Munich", "Germany")), ("Copenhague", (None, None)),
    ("København", ("Copenhagen", "Denmark")), ("Pays-Bas", (None, "Netherland")),
    ("Montréal, Canada", ("Montreal", "Canada")), ("Londres", ("London", "UK")),
    ("Schottland, Glasgow", ("Glasgow", "Scotland")), ("Paris, England", (None, None)),
    ("Chicago, Calif.", (None, None)), ("London, Canada", (None, None)),
    ("São Paulo, Brésil", ("São Paulo", "Brazil")), ("47, Paris", ("Paris", "France")),
])
def test_location(raw, expected):
    assert location(raw) == expected


@pytest.mark.parametrize("years,expected", [
    ((1857, None), "1857–present"), ((1894, 1932), "1894–1932"), ((None, 1912), "–1912"),
    ((None, None), None),
])
def test_years(years, expected):
    assert years_active(*years) == expected


def _facts(**values):
    fields = dict(founded_year=None, closed_year=None, place=None, country=None, successor=None,
                  acquired_by=None, permanently_closed=None, aliases=None)
    return fields | values


def _page(slug, name, **values):
    return dict(name=name, url=f"https://antiquepianoshop.com/online-museum/{slug}/", facts=_facts(**values))


def test_exact_alias_only_and_ambiguity():
    rows = [{"id": 1, "company": "Célan Piano Co."},
            {"id": 2, "company": "Néron"}, {"id": 3, "company": "Neron Co."}]
    exact = _page("marque", "Marque", aliases=["Célan"])
    ambiguous = _page("neron", "Néron")
    approximate = _page("celam", "Célam")
    matched, review = match_pages([exact, ambiguous, approximate], rows)
    assert matched == [(1, exact)]
    assert [row[2:] for row in review] == [("ambigu", "2,3"), ("similaire", "1")]


def test_aps_cache_and_extraction_use_only_the_selection(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    (cache / "index.html").write_text(
        '<a href="/online-museum/factice/">A</a><a href="/online-museum/autre/">B</a>'
        '<a href="https://elsewhere.test/online-museum/factice/">C</a>')
    (cache / "factice.html").write_text(
        '<script>IGNORER</script><div class="entry-content"><div class="et_pb_text_inner">'
        '<h1>Factice</h1><p>Established in 1878.</p></div></div>')
    manifest = fetch(cache, 1)
    assert manifest["index_pages"] == 2 and not manifest["pages"][0]["downloaded"]
    calls = []

    def fake(title, text):
        calls.append((title, text))
        return json.dumps(_facts(founded_year=1878)), {"input": 9, "output": 5}

    rows = extract_aps(cache, out, 1, "factice", call=fake)
    assert rows[0]["facts"]["founded_year"] == 1878
    assert calls == [("Factice", "Factice\nEstablished in 1878.")]
    assert extract_aps(cache, out, 1, "factice", call=fake) == rows
    assert len(calls) == 1
    assert "Established" not in (out / "aps_facts.json").read_text()


def _existing(path):
    base = dict.fromkeys(_REQUIRED, "")
    base.update(created_at="2000-01-01 01:00:00+01", is_white_label="f", updated_at="2000-01-01 00:00:00+00")
    rows = [
        base | dict(id=1, company="Célan", source_key="ref_2017:p1-001", place="Lieu historique",
                    notes="Firme Aster", permanently_closed="f"),
        base | dict(id=2, company="Darel", source_key="ref_2017:p1-002"),
        base | dict(id=3, company="Évran"),
        base | dict(id=4, company="Faron", notes="Founded as a separate workshop."),
        base | dict(id=5, company="Galor", notes="A phrase. " * 20),
    ]
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=_REQUIRED)
        writer.writeheader()
        writer.writerows(rows)


def test_plan_priorities_conflicts_protection_and_notes(tmp_path):
    existing, ref, aps = (tmp_path / name for name in ("existing.csv", "ref.json", "aps.json"))
    _existing(existing)
    ref.write_text(json.dumps([
        dict(source_key="ref_2017:p1-001", fields=dict(place="Ville 1", country="Germany", founded_year=1860,
                                                     years_active="1860–present", permanently_closed=True)),
        dict(source_key="ref_2017:p1-002", fields=dict(place="x" * 121, founded_year=1890,
                                                     years_active="1890–present")),
    ]))
    aps.write_text(json.dumps({"pages": [_page("celan", "Célan", country="France", founded_year=1870),
                                       _page("darel", "Darel", founded_year=1891)]}))
    report = generate(existing, ref, aps, tmp_path)
    assert report["applications"]["historiques"] == {
        "country": 1, "founded_year": 1, "years_active": 1, "acquired_by": 1, "notes": 2,
    }
    assert report["repreneurs_notes_appliques"] == 1
    conflict_rows = list(csv.DictReader((tmp_path / "review_conflicts.csv").open()))
    assert {row["motif"] for row in conflict_rows} == {"annees_en_desaccord", "trop_long"}
    notes = json.loads((tmp_path / "generated_notes.json").read_text())
    assert len(notes) == 2
    assert any("Lieu historique (France)" in n["value"] and "Acquired by Firme Aster." in n["value"] for n in notes)
    assert any("Founded 1891." in n["value"] for n in notes)
    assert all("Founded 1860" not in n["value"] and "Founded 1870" not in n["value"] for n in notes)
    assert "Founded as a separate workshop." not in (tmp_path / "import_facts.sql").read_text()
    assert (tmp_path / "review_notes.csv").read_text().splitlines() == ["manufacturer_id,motif", "4,note_ambigue"]


@pytest.mark.parametrize("value,expected", [
    ("Groupe Astral", "Groupe Astral"), ("YARA", "YARA"), ("Owned by Acme", None),
    ("Group 2000", None), ("A sentence.", None), ("N/A", None), ("The factory", None),
])
def test_company_note(value, expected):
    assert company_note(value) == expected


def test_generated_note_is_bounded_and_existing_paragraph_is_not_added(tmp_path):
    path = tmp_path / "existing.csv"
    _existing(path)
    rows = read_existing(path)
    facts = [dict(manufacturer_id=1, field="founded_year", value="1869", apply=True)]
    alias = {1: ["A" * 800]}
    note, = generated_notes(rows, facts, alias)
    assert note["apply"] and note["value"].startswith("[facts] Founded 1869")
    assert len(note["value"]) <= 600
    rows[0]["notes"] += "\n\n" + note["value"]
    duplicate, = generated_notes(rows, facts, alias)
    assert not duplicate["apply"]
    assert not generated_notes(rows, [], {})
