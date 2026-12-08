import pytest

from import_psa_prices import read_price_rows


HEADER = '"Geolocation","Commodity","2026 October","2026 November"\n'
CUCUMBER = '"CUCUMBER (PIPINO), 1 KG"'


def test_import_scopes_and_normalizes_monthly_prices(tmp_path):
    sample = tmp_path / "sample.csv"
    sample.write_text(HEADER + (
        f'"..NCR - National Capital Region",{CUCUMBER},108.21,100.86\n'
        f'"..IV-A - CALABARZON",{CUCUMBER},..,86.23\n'
        f'"..IV-A - CALABARZON",{CUCUMBER},.,86.23\n'
        f'"..III - Central Luzon",{CUCUMBER},80,90\n'
        '"..IV-A - CALABARZON","TOMATO, 1 KG",50,60\n'
    ), encoding="utf-8-sig")

    rows = read_price_rows([sample])

    assert len(rows) == 3
    assert rows[-1] == {
        "crop_name": "Cucumber",
        "region": "Region IV-A",
        "price_date": "2026-11-01",
        "price_per_kg": 86.23,
        "fair_price_per_kg": 86.23,
        "unit": "kg",
        "source": "PSA OpenSTAT (retail)",
        "is_legacy": False,
    }
    assert {row["price_date"] for row in rows if row["region"] == "National Capital region"} == {
        "2026-10-01", "2026-11-01"
    }


def test_import_rejects_conflicting_observations(tmp_path):
    sample = tmp_path / "sample.csv"
    sample.write_text(HEADER + (
        f'"..IV-A - CALABARZON",{CUCUMBER},..,86.23\n'
        f'"..IV-A - CALABARZON",{CUCUMBER},..,90\n'
    ), encoding="utf-8")

    with pytest.raises(ValueError, match="conflicting prices"):
        read_price_rows([sample])


@pytest.mark.parametrize("value", ["NaN", "-1", "invalid", "0.001", "99999999.999"])
def test_import_rejects_invalid_prices(tmp_path, value):
    sample = tmp_path / "sample.csv"
    sample.write_text(HEADER + f'"..IV-A - CALABARZON",{CUCUMBER},..,{value}\n', encoding="utf-8")

    with pytest.raises(ValueError, match="invalid price"):
        read_price_rows([sample])


def test_mobile_mock_fixture_matches_importer_output():
    # The Market mocks show this fixture; keep it in step with the importer and the PSA sample
    from pathlib import Path
    import json

    root = Path(__file__).resolve().parents[2]
    rows = read_price_rows([root / "backend/tests/fixtures/psa_vegetables_pilot.csv"])
    fixture = json.loads((root / "mobile/src/services/fixtures/psa-cucumber.json").read_text())

    assert fixture == rows
    assert len(rows) == 12
    assert {(r["region"], r["price_per_kg"]) for r in rows if r["price_date"] == "2026-11-01"} == {
        ("National Capital region", 100.86), ("Region IV-A", 86.23)
    }
