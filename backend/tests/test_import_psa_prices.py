import pytest

from app.services.psa_prices import read_price_rows


HEADER = '"Geolocation","Commodity","2026 October","2026 November"\n'
CUCUMBER = '"CUCUMBER (PIPINO), 1 KG"'


def test_import_scopes_and_normalizes_monthly_prices(tmp_path):
    sample = tmp_path / "sample.csv"
    sample.write_text(HEADER + (
        f'"..NCR - National Capital Region",{CUCUMBER},108.21,100.86\n'
        f'"..IV-A - CALABARZON",{CUCUMBER},..,86.23\n'
        f'"..IV-A - CALABARZON",{CUCUMBER},.,86.23\n'
        f'"..Negros Island Region (NIR)",{CUCUMBER},80,90\n'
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
    from app.services.psa_prices import latest_months

    rows = latest_months(read_price_rows([root / "backend/tests/fixtures/psa_pilot_ncr_calabarzon.csv"]))
    fixture = json.loads((root / "mobile/src/services/fixtures/psa-prices.json").read_text())

    assert fixture == rows
    assert len(rows) == 348
    assert {(r["region"], r["price_per_kg"]) for r in rows
            if r["crop_name"] == "Cucumber" and r["price_date"] == "2026-11-01"} == {
        ("National Capital region", 100.86), ("Region IV-A", 86.23)
    }


def test_latest_months_keeps_twelve_report_months():
    from app.services.psa_prices import latest_months

    rows = [{"price_date": f"{year}-{month:02d}-01"} for year in (2025, 2026) for month in range(1, 13)]
    kept = latest_months(rows[:23])   # newest is 2026-11-01

    assert [row["price_date"] for row in kept][::11] == ["2025-12-01", "2026-11-01"]
    assert len(kept) == 12
    assert latest_months([]) == []


def test_psa_crops_do_not_duplicate_wfp_crops():
    # Same name from two surveys would mix two price series in one Market row and chart
    from app.services.psa_prices import CROPS
    from app.services.price_sync import CROP_MAPPING

    assert not set(CROPS.values()) & set(CROP_MAPPING.values())
    assert len(set(CROPS.values())) == len(CROPS)


def test_fetch_builds_query_from_table_metadata(monkeypatch):
    import app.services.psa_prices as psa

    def metadata(commodities):
        return {"variables": [
            {"code": "Geolocation", "values": ["1", "2"], "valueTexts": ["..NCR - National Capital Region", "PHILIPPINES"]},
            {"code": "Commodity", "values": [str(i) for i in range(len(commodities))], "valueTexts": commodities},
            {"code": "Year", "values": ["0", "1", "2"], "valueTexts": ["2024", "2025", "2026"]},
            {"code": "Period", "values": ["0", "12"], "valueTexts": ["November", "Annual"]},
        ]}

    posted = []

    def fake_request(url, body=None):
        if body is None:
            crops = ["CUCUMBER (PIPINO), 1 KG", "TOMATO, 1 KG"] if url.endswith("05.px") else ["TOMATO, 1 KG"]
            return json.dumps(metadata(crops)).encode()
        posted.append((url, body))
        return (HEADER.replace(',"2026 October"', "") + f'"..NCR - National Capital Region",{CUCUMBER},100.86\n').encode()

    import json
    monkeypatch.setattr(psa, "_request_json", fake_request)
    tables = psa.fetch_openstat_tables(today=psa.date(2026, 12, 8))

    assert [url for url, _ in posted] == [psa.OPENSTAT_TABLES.format(5)]   # tables without our crops are skipped
    assert {q["code"]: q["selection"]["values"] for q in posted[0][1]["query"]} == {
        "Geolocation": ["1"], "Commodity": ["0"], "Year": ["1", "2"], "Period": ["0"]
    }
    assert psa.read_price_tables(tables)[0]["price_per_kg"] == 100.86
