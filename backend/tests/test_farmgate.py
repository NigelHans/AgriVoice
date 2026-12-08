"""PSA farmgate prices: import, sync into farmgate_prices, and use in the chat's offer checks."""
import pytest

from app.core.config import settings
from app.services import price_sync
from app.services.psa_prices import (
    FARMGATE_CROPS, FARMGATE_REGIONS, farmgate_region_key, load_farmgate_rows, read_farmgate_rows,
)
from tests.conftest import extraction

HEADER = '"Geolocation","Commodity","2026 August","2026 September"\n'


def test_region_labels_from_every_table_are_recognised():
    labels = [  # spellings seen in the 2026-12 exports: footnotes, capitals and BARMM variants differ by table
        "..REGION IX (ZAMBOANGA PENINSULA) 3/", "..REGION IX (ZAMBOANGA PENINSULA)", "..REGION XIII (Caraga)",
        "..Cordillera Administrative Region (CAR)", "..BANGSAMORO AUTONOMOUS REGION IN MUSLIM MINDANAO (BARMM) 1/",
        "..BANGSAMORO AUTONOMOUS REGION IN MUSLIM MINDANAO 1/", "..National Capital Region (NCR)",
    ]
    assert [FARMGATE_REGIONS.get(farmgate_region_key(label)) for label in labels] == [
        "Region IX", "Region IX", "Region XIII", "Cordillera Administrative region",
        "Autonomous region in Muslim Mindanao", "Autonomous region in Muslim Mindanao", "National Capital region",
    ]
    assert FARMGATE_REGIONS.get(farmgate_region_key("..NEGROS ISLAND REGION (NIR) 2/")) is None   # skipped


def test_zero_means_not_reported(tmp_path):
    sample = tmp_path / "f.csv"
    sample.write_text(HEADER + (
        '"..REGION III (CENTRAL LUZON)","Palay [Paddy] Other Variety, dry (conv. to 14% mc)",0.00,19.51\n'
        '"..REGION I (ILOCOS REGION)","Onion, red creole (Bermuda red)",0.00,..\n'
        '"..REGION III (CENTRAL LUZON)","Arrowroot",30,31\n'   # not mapped: skipped
    ), encoding="utf-8-sig")

    assert read_farmgate_rows([sample]) == [{
        "crop_name": "Rice", "region": "Region III", "price_date": "2026-09-01", "price_per_kg": 19.51,
        "commodity": "Palay [Paddy] Other Variety, dry (conv. to 14% mc)", "source": "PSA OpenSTAT (farmgate)",
    }]


def test_farmgate_crops_are_crops_the_chat_knows():
    assert set(FARMGATE_CROPS.values()) <= set(price_sync.CROP_NAMES)
    assert len(set(FARMGATE_CROPS.values())) == len(FARMGATE_CROPS)   # one variety per crop


def test_committed_farmgate_exports_cover_every_mapped_crop():
    rows = load_farmgate_rows()
    assert {row["crop_name"] for row in rows} == set(FARMGATE_CROPS.values())
    assert len({row["region"] for row in rows}) >= 15          # every region but NCR (no farms) reports
    assert all(row["price_per_kg"] > 0 for row in rows)


def test_run_farmgate_sync_upserts_into_its_own_table(tmp_path, monkeypatch, fake_supabase):
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_KEY", "test-key")
    db = fake_supabase()
    (tmp_path / "01.csv").write_text(
        HEADER + '"..REGION III (CENTRAL LUZON)","Palay [Paddy] Other Variety, dry (conv. to 14% mc)",19.10,19.51\n',
        encoding="utf-8-sig")

    assert price_sync.run_farmgate_sync(tmp_path) == 2

    assert db.market_prices.executed == []                       # retail table untouched
    (op, args, kwargs), = db.farmgate_prices.executed[0]
    assert op == "upsert" and kwargs == {"on_conflict": "crop_name,region,price_date"}
    assert {row["price_date"] for row in args[0]} == {"2026-08-01", "2026-09-01"}
    assert all(row["updated_at"] for row in args[0])


def test_run_farmgate_sync_never_raises_when_the_table_is_missing(tmp_path, monkeypatch, fake_supabase):
    # Before migration 004 the upsert fails; the sync logs it and the other syncs still run
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_KEY", "test-key")
    fake_supabase(error=RuntimeError('relation "farmgate_prices" does not exist'))
    (tmp_path / "01.csv").write_text(
        HEADER + '"..REGION III (CENTRAL LUZON)","Tomato",20,21\n', encoding="utf-8-sig")
    assert price_sync.run_farmgate_sync(tmp_path) == 0


ONION_RETAIL = {"price_per_kg": 120, "region": "Region III", "price_date": "2026-11-01",
                "source": "PSA OpenSTAT (retail)", "is_legacy": False}
ONION_FARMGATE = {"price_per_kg": 72.5, "region": "Region III", "price_date": "2026-09-01",
                  "commodity": "Onion, red creole (Bermuda red)"}


def _ask_onion(client, fake_groq, location="Region III"):
    groq = fake_groq(chat_replies=[extraction(intent="negotiation", crop="onion", weight_kg=100, offer_per_kg=50), "OK"])
    response = client.post("/api/v1/chat/ask", json={"message": "100 kilo sibuyas, 50 piso", "location": location})
    assert response.status_code == 200
    return groq.chat_calls[1]["messages"][0]["content"], response.json()["analysis"]


def test_offer_is_judged_against_the_regional_farmgate_price(client, fake_groq, fake_supabase):
    db = fake_supabase(respond=lambda f: [ONION_RETAIL], farmgate=lambda f: [ONION_FARMGATE])

    prompt, analysis = _ask_onion(client, fake_groq)

    assert "farmgate price" in prompt and "₱72.50/kg" in prompt and "Region III" in prompt
    assert "Onion, red creole (Bermuda red)" in prompt and "2026-09-01" in prompt
    assert "another region" not in prompt
    assert "farmgate prices are normally lower" not in prompt      # the guess is replaced by the real figure
    assert analysis["fair_price_per_kg"] == 120.0                   # the app's retail figure is unchanged
    assert ("region", "Region III") in [args for op, args, _ in db.farmgate_prices.executed[0] if op == "ilike"]


def test_farmgate_from_another_region_is_labelled(client, fake_groq, fake_supabase):
    def farmgate(filters):   # nothing for the farmer's region, a price elsewhere
        return [] if any(op == "ilike" and args[0] == "region" for op, args, _ in filters) else [ONION_FARMGATE]
    fake_supabase(respond=lambda f: [ONION_RETAIL], farmgate=farmgate)

    prompt, _ = _ask_onion(client, fake_groq, location="National Capital region")

    assert "₱72.50/kg" in prompt and "from another region" in prompt


@pytest.mark.parametrize("farmgate", [lambda f: [], lambda f: (_ for _ in ()).throw(RuntimeError("no table"))])
def test_without_a_farmgate_price_the_retail_note_stays(client, fake_groq, fake_supabase, farmgate):
    fake_supabase(respond=lambda f: [ONION_RETAIL], farmgate=farmgate)
    prompt, analysis = _ask_onion(client, fake_groq)
    assert "farmgate prices are normally lower" in prompt
    assert analysis["fair_price_per_kg"] == 120.0
