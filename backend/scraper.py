"""
Manual market price sync (UN-WFP, then the PSA exports in data/psa).
Usage (from backend/):  python scraper.py
"""
import logging

from app.services.price_sync import sync_all_prices

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    count = sync_all_prices()
    print(f"Upserted {count} market price rows.")
