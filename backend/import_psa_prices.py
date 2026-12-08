"""Preview PSA OpenSTAT monthly retail prices as market_prices JSON rows.

Reads OpenSTAT CSV exports, or downloads the tables with --fetch. Prints JSON; never touches Supabase.
"""

import argparse
import csv
import io
import json
import urllib.error
import urllib.request
from calendar import month_name
from collections.abc import Iterable
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path


# PSA region (as OpenSTAT spells it) -> exact region value stored in market_prices (UN-WFP spelling).
# shortcut: Negros Island Region (NIR) is skipped; the app has no NIR region yet.
REGIONS = {
    "..NCR - National Capital Region": "National Capital region",
    "..CAR - Cordillera Administrative Region": "Cordillera Administrative region",
    "..I - Ilocos Region": "Region I",
    "..II - Cagayan Valley": "Region II",
    "..III - Central Luzon": "Region III",
    "..IV-A - CALABARZON": "Region IV-A",
    "..MIMAROPA Region": "Region IV-B",
    "..V - Bicol Region": "Region V",
    "..VI - Western Visayas": "Region VI",
    "..VII - Central Visayas": "Region VII",
    "..VIII - Eastern Visayas": "Region VIII",
    "..IX - Zamboanga Peninsula": "Region IX",
    "..X - Northern Mindanao": "Region X",
    "..XI - Davao Region": "Region XI",
    "..XII - SOCCSKSARGEN": "Region XII",
    "..XIII - Caraga": "Region XIII",
    "..BARMM - Bangsamoro Autonomous Region in Muslim Mindanao": "Autonomous region in Muslim Mindanao",
}
# Farm produce the UN-WFP sync does not already cover, priced per kg and reported in at least
# 5 of 17 regions (checked 2026-12, Sep-Nov 2026). Where PSA has several varieties, the one most
# regions report. Left out: imported fruit, corn grits, coconuts (priced per piece).
CROPS = {
    # Cereals
    "RICE, SPECIAL, 1 KG": "Special Rice",
    "WHOLE CORN ON THE COB, SWEET CORN, 1 KG": "Sweet Corn",
    "WHOLE CORN ON THE COB, WHITE, 1 KG": "White Corn",
    "WHOLE CORN GRAIN, YELLOW, 1 KG": "Yellow Corn",
    # Rootcrops
    "CASSAVA (KAMOTENG KAHOY), 1 KG": "Cassava",
    "GABI TUBERS, NATIVE, 1 KG": "Taro",
    "SWEET POTATO (CAMOTE), NATIVE, 1 KG": "Sweet Potato",
    "RADDISH (LABANOS), 1 KG": "Radish",
    "UBE, 1 KG": "Purple Yam",
    # Condiments
    "ONION, NATIVE, 1 KG": "Native Onion",
    "ONION WHITE (YELLOW GRANEX), 1 KG": "White Onion",
    # Fruit vegetables
    "CUCUMBER (PIPINO), 1 KG": "Cucumber",
    "OKRA, 1 KG": "Okra",
    "PATOLA, 1 KG": "Sponge Gourd",
    # Leafy vegetables
    "PECHAY, NATIVE, 1 KG": "Pechay",
    "ONION LEAVES, 1 KG": "Spring Onion",
    "KANGKONG, 1 KG": "Water Spinach",
    "CAMOTE TOPS, 1 KG": "Sweet Potato Tops",
    "ALUGBATI, 1 KG": "Malabar Spinach",
    "CAULIFLOWER, 1 KG": "Cauliflower",
    # Fruits
    "FRESH FRUIT, AVOCADO, 1 KG": "Avocado",
    "FRESH FRUIT, WATERMELON, PAKWAN, MEDIUM, 1 KG": "Watermelon",
    "FRESH FRUIT, PINEAPPLE, PINYA, MEDIUM, 1 KG": "Pineapple",
    "FRESH FRUIT, PAPAYA, NATIVE, MEDIUM, 1 KG": "Papaya",
    "FRESH FRUIT, GUAVA, BAYABAS, 1 KG": "Guava",
    "FRESH FRUIT, LANZONES, 1 KG": "Lanzones",
    "FRESH FRUIT, MANDARIN, DALANGHITA, MEDIUM, 1 KG": "Mandarin",
    "FRESH FRUIT, ORANGE, DALANDAN, MEDIUM, 1 KG": "Dalandan",
    "FRESH FRUIT, MANGO, INDIAN, MEDIUM, 1 KG": "Indian Mango",
}
# 2018-based retail price tables (new geographic codes): cereals, rootcrops, beans, condiments,
# fruit vegetables, leafy vegetables, fruits. 08 commercial crops is coconut only (per piece).
OPENSTAT_TABLES = "https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/2M/2018NEW/0042M4ARN{:02d}.px"
TABLE_NUMBERS = range(1, 8)
HISTORY_MONTHS = 12
MONTHS = {name: number for number, name in enumerate(month_name) if number}
SOURCE = "PSA OpenSTAT (retail)"
MAX_PRICE = Decimal("99999999.99")
CENT = Decimal("0.01")


def read_price_rows(paths: list[Path]) -> list[dict]:
    return read_price_tables([(str(path), io.StringIO(path.read_text(encoding="utf-8-sig"), newline="")) for path in paths])


def read_price_tables(tables: list[tuple[str, Iterable[str]]]) -> list[dict]:
    """Parse OpenSTAT CSV tables (Geolocation, Commodity, then one column per month)."""
    rows = {}
    for path, stream in tables:
        reader = csv.DictReader(stream)
        headers = reader.fieldnames or []
        if headers[:2] != ["Geolocation", "Commodity"] or len(headers) < 3:
            raise ValueError(f"{path}: expected Geolocation, Commodity, and monthly price columns")

        periods = {}
        for column in headers[2:]:
            year, _, month = column.partition(" ")
            if month not in MONTHS or len(year) != 4 or not year.isascii() or not year.isdecimal():
                raise ValueError(f"{path}: expected a monthly column such as '2026 November', got {column!r}")
            if column in periods:
                raise ValueError(f"{path}: duplicate monthly column {column!r}")
            periods[column] = date(int(year), MONTHS[month], 1).isoformat()

        for record in reader:
            location = f"{path}:{reader.line_num}"
            if None in record or None in record.values():
                raise ValueError(f"{location}: expected one value per column")
            region = REGIONS.get(record["Geolocation"].strip())
            crop = CROPS.get(record["Commodity"].strip())
            if region is None or crop is None:
                continue
            for column, reported_month in periods.items():
                value = record[column].strip()
                if value in {"", ".", ".."}:
                    continue
                try:
                    price = Decimal(value)
                except InvalidOperation:
                    raise ValueError(f"{location}: invalid price {value!r} for {column}") from None
                if not price.is_finite() or not CENT <= price <= MAX_PRICE or price != price.quantize(CENT):
                    raise ValueError(f"{location}: invalid price {value!r} for {column}")
                key = (crop, region, reported_month)
                if key in rows and rows[key] != price:
                    raise ValueError(f"{location}: conflicting prices for {crop}, {region}, {reported_month}")
                rows[key] = price

    return [
        {
            "crop_name": crop,
            "region": region,
            "price_date": reported_month,
            "price_per_kg": float(price),
            "fair_price_per_kg": float(price),
            "unit": "kg",
            "source": SOURCE,
            "is_legacy": False,
        }
        for (crop, region, reported_month), price in sorted(rows.items())
    ]


def latest_months(rows: list[dict], months: int = HISTORY_MONTHS) -> list[dict]:
    """Keep the last `months` report months (counted back from the newest row), like the WFP sync's year."""
    if not rows:
        return rows
    newest = date.fromisoformat(max(row["price_date"] for row in rows))
    dropped = newest.year * 12 + (newest.month - 1) - months   # zero-based month just before the window
    before = date(dropped // 12, dropped % 12 + 1, 1).isoformat()
    return [row for row in rows if row["price_date"] > before]


def _request_json(url: str, body: dict | None = None) -> bytes:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return response.read()


def fetch_openstat_tables(today: date | None = None) -> list[tuple[str, io.StringIO]]:
    """Download this year's and last year's monthly prices for REGIONS x CROPS, one CSV per table."""
    today = today or date.today()
    years = {str(today.year - 1), str(today.year)}
    tables = []
    for number in TABLE_NUMBERS:
        url = OPENSTAT_TABLES.format(number)
        meta = json.loads(_request_json(url))
        wanted = {"Geolocation": REGIONS.keys(), "Commodity": CROPS.keys(), "Year": years, "Period": MONTHS.keys()}
        query = []
        for variable in meta["variables"]:
            allowed = wanted.get(variable["code"])
            if allowed is None:
                raise ValueError(f"{url}: unexpected variable {variable['code']!r}")
            codes = [code for code, text in zip(variable["values"], variable["valueTexts"]) if text in allowed]
            if not codes:   # e.g. a table with none of our crops
                break
            query.append({"code": variable["code"], "selection": {"filter": "item", "values": codes}})
        else:
            text = _request_json(url, {"query": query, "response": {"format": "csv"}}).decode("utf-8-sig")
            tables.append((url, io.StringIO(text, newline="")))
    return tables


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", nargs="*", type=Path, help="OpenSTAT CSV exports with months as columns")
    parser.add_argument("--fetch", action="store_true", help="download the tables from PSA OpenSTAT instead")
    parser.add_argument("--compact", action="store_true", help="print JSON on one line")
    args = parser.parse_args()
    if args.fetch == bool(args.csv):
        parser.error("give CSV files or --fetch, not both")
    try:
        tables = fetch_openstat_tables() if args.fetch else None
        rows = latest_months(read_price_tables(tables) if tables is not None else read_price_rows(args.csv))
    except (OSError, ValueError, KeyError, csv.Error, urllib.error.URLError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(rows, indent=None if args.compact else 2, allow_nan=False))


if __name__ == "__main__":
    main()
