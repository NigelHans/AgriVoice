"""Request limits on the Groq-backed endpoints (voice, chat, translate)."""
import pytest

from app.core import security
from app.core.config import settings


def _translate(client, ip="203.0.113.1", **headers):
    return client.post("/api/v1/chat/translate", json={"text": "Hi", "language": "en"},
                       headers={"CF-Connecting-IP": ip, **headers})


@pytest.fixture
def groq(fake_groq):
    return fake_groq(chat_replies=["Hi"] * 50)


def test_per_minute_limit_refuses_with_retry_after(client, groq, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 2)

    assert [_translate(client).status_code for _ in range(2)] == [200, 200]
    refused = _translate(client)

    assert refused.status_code == 429
    assert refused.json()["detail"] == "Too many questions at once. Please wait a minute."
    assert 1 <= int(refused.headers["Retry-After"]) <= 61
    assert len(groq.chat_calls) == 2                          # the refused request never reached Groq
    assert _translate(client, ip="203.0.113.2").status_code == 200   # other clients are unaffected


def test_per_day_limit(client, groq, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_DAY", 1)
    assert _translate(client).status_code == 200
    assert _translate(client).json()["detail"] == "Daily question limit reached. Please try again tomorrow."


def test_refused_requests_do_not_use_up_the_global_budget(client, groq, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 1)
    monkeypatch.setattr(settings, "RATE_LIMIT_GLOBAL_PER_DAY", 3)

    assert _translate(client, ip="a").status_code == 200
    assert [_translate(client, ip="a").status_code for _ in range(5)] == [429] * 5   # spammer is refused...
    assert _translate(client, ip="b").status_code == 200    # ...without locking everyone else out
    assert _translate(client, ip="c").status_code == 200
    busy = _translate(client, ip="d")
    assert busy.status_code == 429 and "busy today" in busy.json()["detail"]


def test_wrong_key_is_rejected_before_the_limit_counts(client, groq, monkeypatch):
    monkeypatch.setattr(settings, "APP_API_KEY", "test-key")
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 1)

    assert [_translate(client, **{"X-App-Key": "nope"}).status_code for _ in range(3)] == [401] * 3
    assert _translate(client, **{"X-App-Key": "test-key"}).status_code == 200


def test_limit_window_resets(client, groq, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 1)
    now = [1_000_040.0]   # 20 s into a minute window (1_000_020 is a multiple of 60)
    monkeypatch.setattr(security.time, "time", lambda: now[0])

    assert _translate(client).status_code == 200
    assert _translate(client).status_code == 429
    now[0] += 40          # next minute
    assert _translate(client).status_code == 200


def test_voice_and_chat_are_limited_but_market_is_not(client, fake_groq, fake_supabase, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 0)
    fake_supabase()
    headers = {"CF-Connecting-IP": "203.0.113.9"}
    assert client.post("/api/v1/chat/ask", json={"message": "Hi"}, headers=headers).status_code == 429
    assert client.post("/api/v1/voice/transcribe", files={"audio": ("a.m4a", b"x", "audio/mp4")},
                       headers=headers).status_code == 429
    assert client.get("/api/v1/market/prices", headers=headers).status_code == 200


def test_old_windows_are_dropped_when_tracking_is_full(client, groq, monkeypatch):
    monkeypatch.setattr(security, "MAX_TRACKED", 3)
    now = [1_000_020.0]
    monkeypatch.setattr(security.time, "time", lambda: now[0])
    _translate(client)                    # 3 entries: global, day, minute
    now[0] += 60                          # minute window over
    _translate(client)

    assert len(security._counts) == 3     # the finished minute entry was dropped, day counts kept
    assert security._counts[("day", "203.0.113.1", security._window("day", now[0]))] == 2
