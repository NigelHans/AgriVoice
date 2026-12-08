"""
Market Price Service
Reads crop prices from Supabase and provides price history for trend charts.
"""
import logging
import time
from datetime import date, timedelta

from app.core.errors import ExternalServiceError
from app.core.supabase_client import get_supabase_client
from app.schemas.market import MarketPriceList, CropPriceHistory, CropPrice, PricePoint

logger = logging.getLogger(__name__)

PAGE_SIZE = 1000          # Supabase (PostgREST) returns at most 1000 rows per request
PRICE_WINDOW_DAYS = 180   # the price list only needs recent months; older rows are history
PRICE_CACHE_SECONDS = 600 # prices change monthly; the price sync clears the cache after writing

# The unfiltered list the Market screen loads (several Supabase pages); filtered calls are not cached
_price_cache: tuple[float, MarketPriceList] | None = None


def clear_price_cache() -> None:
    global _price_cache
    _price_cache = None


def clean_filter_value(value: str) -> str:
    """Strip LIKE / PostgREST wildcard characters so user text is matched literally."""
    return "".join(ch for ch in value if ch not in "%_*\\").strip()


def _execute(query):
    try:
        return query.execute()
    except Exception as exc:
        logger.exception("Supabase query failed")
        raise ExternalServiceError("Price database", str(exc)) from exc


def _fetch_all(build_query) -> list[dict]:
    """All rows of a query, one page at a time. build_query() makes a fresh query for each page."""
    rows: list[dict] = []
    start = 0
    while True:
        page = _execute(build_query().range(start, start + PAGE_SIZE - 1)).data
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows
        start += PAGE_SIZE


async def get_prices(region: str = "", crop: str = "") -> MarketPriceList:
    """
    Latest known price for every crop/region, optionally filtered by region and/or crop.
    Verified rows always win over legacy rows (is_legacy), whose price_date is only a sync date.
    """
    global _price_cache
    region, crop = clean_filter_value(region), clean_filter_value(crop)
    unfiltered = not region and not crop
    if unfiltered and _price_cache and time.monotonic() - _price_cache[0] < PRICE_CACHE_SECONDS:
        return _price_cache[1]

    db = get_supabase_client()
    since = (date.today() - timedelta(days=PRICE_WINDOW_DAYS)).isoformat()

    def build_query():
        query = db.table("market_prices").select("*").gte("price_date", since)
        if region:
            query = query.ilike("region", f"%{region}%")
        if crop:
            query = query.ilike("crop_name", f"%{crop}%")
        # id breaks ties so pages never overlap or skip rows
        return query.order("is_legacy").order("price_date", desc=True).order("id")

    # Rows arrive verified-first, newest first, so the first row per crop/region is the one to show
    latest: dict[tuple[str, str], CropPrice] = {}
    for row in _fetch_all(build_query):
        key = (row["crop_name"], row["region"])
        if key not in latest:
            latest[key] = CropPrice(**row)

    prices = sorted(latest.values(), key=lambda p: (p.crop_name, p.region))
    result = MarketPriceList(prices=prices, count=len(prices))
    if unfiltered:
        _price_cache = (time.monotonic(), result)
    return result


async def get_price_history(crop_name: str, days: int = 30, region: str | None = None) -> CropPriceHistory:
    """Fetch price history for a single crop over the past N days (verified report dates only)."""
    db = get_supabase_client()
    # Whole months: monthly reports are dated the 1st (PSA) or mid-month (WFP), so a plain 365-day
    # window drops the oldest month's report
    since = (date.today() - timedelta(days=days)).replace(day=1).isoformat()

    def build_query():
        query = (
            db.table("market_prices")
            .select("price_date, price_per_kg, region")
            .ilike("crop_name", clean_filter_value(crop_name))
            .eq("is_legacy", False)
            .gte("price_date", since)
        )
        if region is not None:
            query = query.eq("region", region)
        return query.order("price_date").order("id")

    points = [PricePoint(**row) for row in _fetch_all(build_query)]
    return CropPriceHistory(crop_name=crop_name, history=points)
