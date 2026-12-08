"""Preview PSA OpenSTAT retail prices as market_prices JSON rows. Never touches Supabase.

Usage (from the repository root):
  python backend/import_psa_prices.py backend/data/psa/*.csv > psa-preview.json
  python backend/import_psa_prices.py --fetch      # OpenSTAT currently answers scripts with HTTP 403
"""

import argparse
import csv
import json
import urllib.error
from pathlib import Path

from app.services.psa_prices import fetch_openstat_tables, latest_months, read_price_rows, read_price_tables


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", nargs="*", type=Path, help="OpenSTAT CSV exports with months as columns")
    parser.add_argument("--fetch", action="store_true", help="download the tables from PSA OpenSTAT instead")
    parser.add_argument("--compact", action="store_true", help="print JSON on one line")
    args = parser.parse_args()
    if args.fetch == bool(args.csv):
        parser.error("give either CSV files or --fetch")
    try:
        tables = fetch_openstat_tables() if args.fetch else None
        rows = latest_months(read_price_tables(tables) if tables is not None else read_price_rows(args.csv))
    except (OSError, ValueError, KeyError, csv.Error, urllib.error.URLError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(rows, indent=None if args.compact else 2, allow_nan=False))


if __name__ == "__main__":
    main()
