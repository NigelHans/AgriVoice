"""Preview PSA OpenSTAT monthly retail prices as market_prices JSON rows."""

import argparse
import csv
import json
from calendar import month_name
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path


REGIONS = {
    "..NCR - National Capital Region": "National Capital region",
    "..IV-A - CALABARZON": "Region IV-A",
}
CROPS = {
    "FRESH FRUIT, AVOCADO, 1 KG": "Avocado",
    "FRESH FRUIT, WATERMELON, PAKWAN, MEDIUM, 1 KG": "Watermelon",
    "CUCUMBER (PIPINO), 1 KG": "Cucumber",
    "OKRA, 1 KG": "Okra",
}
MONTHS = {name: number for number, name in enumerate(month_name) if number}
SOURCE = "PSA OpenSTAT (retail)"
MAX_PRICE = Decimal("99999999.99")
CENT = Decimal("0.01")


def read_price_rows(paths: list[Path]) -> list[dict]:
    rows = {}
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as stream:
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="+", type=Path, help="OpenSTAT CSV exports with months as columns")
    args = parser.parse_args()
    try:
        rows = read_price_rows(args.csv)
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(rows, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
