"""
Protection for the endpoints that spend Groq quota (voice, chat, translate).

- App key: enabled only when APP_API_KEY is set (the hosted backend); local dev and tests stay open.
  shortcut: one shared key, embedded in the app, so it stops casual misuse, not a determined user
  who extracts it from the APK. The request limits below cap what such a user can spend.
- Request limits: per client per minute and per day, plus a daily cap for all clients together.
"""
import hmac
import time

from fastapi import Header, HTTPException, Request

from app.core.config import settings


async def require_app_key(x_app_key: str | None = Header(default=None)) -> None:
    if settings.APP_API_KEY and not hmac.compare_digest(x_app_key or "", settings.APP_API_KEY):
        raise HTTPException(status_code=401, detail="Missing or invalid app key.")


# (limit name, client, window number) -> requests so far.
# shortcut: in memory, so counts reset when the server restarts and aren't shared between instances;
# fine for one Render instance, move to Redis or the database if the backend ever runs several.
_counts: dict[tuple[str, str, int], int] = {}
WINDOW_SECONDS = {"global": 86400, "day": 86400, "minute": 60}
MAX_TRACKED = 50_000   # entries; finished windows are dropped beyond this


def reset_request_limits() -> None:
    _counts.clear()


def client_id(request: Request) -> str:
    # Render sits behind Cloudflare, which overwrites CF-Connecting-IP with the caller's address
    # (the first X-Forwarded-For entry can be faked). Locally there is no proxy: use the socket address.
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")


def _window(name: str, now: float) -> int:
    return int(now // WINDOW_SECONDS[name])


async def limit_requests(request: Request) -> None:
    now = time.time()
    client = client_id(request)
    checks = (
        ("global", "all", settings.RATE_LIMIT_GLOBAL_PER_DAY, "AgriVoice is busy today. Please try again tomorrow."),
        ("day", client, settings.RATE_LIMIT_PER_DAY, "Daily question limit reached. Please try again tomorrow."),
        ("minute", client, settings.RATE_LIMIT_PER_MINUTE, "Too many questions at once. Please wait a minute."),
    )
    # Check every limit before counting, so a refused request never uses up anyone's budget
    for name, key, limit, message in checks:
        window = _window(name, now)
        if _counts.get((name, key, window), 0) >= limit:
            retry_after = int((window + 1) * WINDOW_SECONDS[name] - now) + 1
            raise HTTPException(status_code=429, detail=message, headers={"Retry-After": str(retry_after)})

    if len(_counts) >= MAX_TRACKED:
        for stale in [k for k in _counts if k[2] != _window(k[0], now)]:
            del _counts[stale]
    for name, key, _, _ in checks:
        counted = (name, key, _window(name, now))
        _counts[counted] = _counts.get(counted, 0) + 1
