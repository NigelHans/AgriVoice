"""PSA OpenSTAT monthly retail prices as market_prices rows.

Reads OpenSTAT CSV exports (backend/data/psa/), or downloads the tables. No database access here:
price_sync.run_psa_sync writes the rows, import_psa_prices.py previews them as JSON.
"""

import csv
import io
import json
import re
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
DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "psa"   # backend/data/psa
MONTHS = {name: number for number, name in enumerate(month_name) if number}
SOURCE = "PSA OpenSTAT (retail)"
MAX_PRICE = Decimal("99999999.99")
CENT = Decimal("0.01")


def read_price_rows(paths: list[Path]) -> list[dict]:
    return read_price_tables(_open(paths))


def _open(paths: list[Path]) -> list[tuple[str, io.StringIO]]:
    return [(str(path), io.StringIO(path.read_text(encoding="utf-8-sig"), newline="")) for path in paths]


def read_price_tables(tables: list[tuple[str, Iterable[str]]]) -> list[dict]:
    """Retail market_prices rows from OpenSTAT CSV tables (Geolocation, Commodity, then one column per month)."""
    parsed = _parse_tables(tables, REGIONS, CROPS, lambda label: label.strip())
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
        for (crop, region, reported_month), (price, _) in sorted(parsed.items())
    ]


def _parse_tables(tables, regions: dict[str, str], crops: dict[str, str], region_key) -> dict:
    """{(crop, region, first day of month): (price, PSA commodity)}; blanks, '..' and 0 mean no report."""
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
            region = regions.get(region_key(record["Geolocation"]))
            commodity = record["Commodity"].strip()
            crop = crops.get(commodity)
            if region is None or crop is None:
                continue
            for column, reported_month in periods.items():
                value = record[column].strip()
                if value in {"", ".", "..", "-"}:
                    continue
                try:
                    price = Decimal(value)
                except InvalidOperation:
                    raise ValueError(f"{location}: invalid price {value!r} for {column}") from None
                if price == 0:   # PSA's farmgate tables write 0.00 for "not reported"
                    continue
                if not price.is_finite() or not CENT <= price <= MAX_PRICE or price != price.quantize(CENT):
                    raise ValueError(f"{location}: invalid price {value!r} for {column}")
                key = (crop, region, reported_month)
                if key in rows and rows[key][0] != price:
                    raise ValueError(f"{location}: conflicting prices for {crop}, {region}, {reported_month}")
                rows[key] = (price, commodity)
    return rows


# --- Farmgate prices: what farmers are paid at the farm (PSA OpenSTAT, Prices > Farmgate Prices (New Series)) ---

FARMGATE_SOURCE = "PSA OpenSTAT (farmgate)"
FARMGATE_DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "psa-farmgate"   # backend/data/psa-farmgate


def farmgate_region_key(label: str) -> str:
    """"..REGION IX (ZAMBOANGA PENINSULA) 3/" -> "REGION IX (ZAMBOANGA PENINSULA)": the tables differ in
    footnote marks and capitals."""
    return re.sub(r"\s+\d+/$", "", label.strip().lstrip(".")).strip().upper()


# shortcut: Negros Island Region (NIR) is skipped, like the retail import; the app has no NIR region yet.
FARMGATE_REGIONS = {
    "NATIONAL CAPITAL REGION (NCR)": "National Capital region",
    "CORDILLERA ADMINISTRATIVE REGION (CAR)": "Cordillera Administrative region",
    "REGION I (ILOCOS REGION)": "Region I",
    "REGION II (CAGAYAN VALLEY)": "Region II",
    "REGION III (CENTRAL LUZON)": "Region III",
    "REGION IV-A (CALABARZON)": "Region IV-A",
    "MIMAROPA REGION": "Region IV-B",
    "REGION V (BICOL REGION)": "Region V",
    "REGION VI (WESTERN VISAYAS)": "Region VI",
    "REGION VII (CENTRAL VISAYAS)": "Region VII",
    "REGION VIII (EASTERN VISAYAS)": "Region VIII",
    "REGION IX (ZAMBOANGA PENINSULA)": "Region IX",
    "REGION X (NORTHERN MINDANAO)": "Region X",
    "REGION XI (DAVAO REGION)": "Region XI",
    "REGION XII (SOCCSKSARGEN)": "Region XII",
    "REGION XIII (CARAGA)": "Region XIII",
    "BANGSAMORO AUTONOMOUS REGION IN MUSLIM MINDANAO (BARMM)": "Autonomous region in Muslim Mindanao",
    "BANGSAMORO AUTONOMOUS REGION IN MUSLIM MINDANAO": "Autonomous region in Muslim Mindanao",
}
# PSA farmgate commodity -> crop name used in market_prices (and the chat). One variety per crop: the
# one matching the retail item (Rice -> palay, White Corn -> green corn on the cob, Peanut -> shelled),
# otherwise the one reported in most regions (checked 2026-12, Jul-Sep 2026).
FARMGATE_CROPS = {
    "Palay [Paddy] Other Variety, dry (conv. to 14% mc)": "Rice",
    "Green Corn (Maize, green), White": "White Corn",
    "Corngrain [Maize] Yellow, matured": "Yellow Corn",
    "Carrot": "Carrot",
    "Cassava for food, fresh tubers": "Cassava",
    "Gabi for ginataan, Cebu [Taro]": "Taro",
    "Radish": "Radish",
    "Camote [Sweet potato]": "Sweet Potato",
    "Ubi [Greater yam]": "Purple Yam",
    "Potato": "Potato",
    "Mongo [Mungbean], green, labo": "Mung Bean",
    "Peanut, without shell, dry": "Peanut",
    "Sitao [Stringbeans]": "String Bean",
    "Habitchuelas [Snap beans]": "Green Bean",
    "Garlic, dried bulb": "Garlic",
    "Ginger, Native": "Ginger",
    "Spring onion": "Spring Onion",
    "Onion, red creole (Bermuda red)": "Onion",
    "Onion, red shallot (Sibuyas Tagalog)": "Native Onion",
    "Onion, yellow granex (Bermuda white)": "White Onion",
    "Ampalaya fruit [Bitter gourd]": "Bitter Gourd",
    "Chayote fruit": "Chayote",
    "Cucumber": "Cucumber",
    "Eggplant, long, purple": "Eggplant",
    "Okra [Lady's finger]": "Okra",
    "Patola, Native": "Sponge Gourd",
    "Squash fruit": "Squash",
    "Tomato": "Tomato",
    "Upo [Bottle gourd]": "Bottle Gourd",
    "Alugbati": "Malabar Spinach",
    "Cabbage": "Cabbage",
    "Camote tops": "Sweet Potato Tops",
    "Cauliflower": "Cauliflower",
    "Kangkong [Swamp cabbage]": "Water Spinach",
    "Chinese cabbage (Wongbok, Pechay Baguio)": "Chinese Cabbage",
    "Pechay, native": "Pechay",
    "Avocado": "Avocado",
    "Banana Lakatan, green": "Lakatan Banana",
    "Banana Latundan, green": "Latundan Banana",
    "Banana Saba, green": "Saba Banana",
    "Calamansi": "Calamansi",
    "Guava": "Guava",
    "Lanzones": "Lanzones",
    "Mango Carabao, green": "Carabao Mango",
    "Mango Indian, green": "Indian Mango",
    "Mandarin Ladu": "Mandarin",
    "Papaya native": "Papaya",
    "Pineapple Hawaiian": "Pineapple",
    "Watermelon": "Watermelon",
}


def read_farmgate_rows(paths: list[Path]) -> list[dict]:
    """farmgate_prices rows (see database/migrations/004) from OpenSTAT farmgate CSV exports."""
    parsed = _parse_tables(_open(paths), FARMGATE_REGIONS, FARMGATE_CROPS, farmgate_region_key)
    return [
        {"crop_name": crop, "region": region, "price_date": reported_month, "price_per_kg": float(price),
         "commodity": commodity, "source": FARMGATE_SOURCE}
        for (crop, region, reported_month), (price, commodity) in sorted(parsed.items())
    ]


def load_farmgate_rows(data_dir: Path = FARMGATE_DATA_DIR) -> list[dict]:
    """Farmgate rows for the last HISTORY_MONTHS months from every CSV export in data_dir."""
    paths = sorted(data_dir.glob("*.csv"))
    if not paths:
        raise ValueError(f"no PSA farmgate CSV exports in {data_dir}")
    return latest_months(read_farmgate_rows(paths))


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


def load_psa_rows(data_dir: Path = DATA_DIR) -> list[dict]:
    """Rows for the last HISTORY_MONTHS months from every CSV export in data_dir."""
    paths = sorted(data_dir.glob("*.csv"))
    if not paths:
        raise ValueError(f"no PSA CSV exports in {data_dir}")
    return latest_months(read_price_rows(paths))
