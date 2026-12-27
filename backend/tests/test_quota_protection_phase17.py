"""Phase 17 regression tests: quota protection, graceful fallback, dedup, and background sync."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import config
from app.services.cricket_provider import (
    QuotaExceededError,
    _mark_quota_exceeded,
    cricket_cache,
    fetch_external_matches,
    reset_quota_state,
)
from app.services.fixture_sync import FixtureSyncManager, fixture_sync_manager


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    settings = config.get_settings()
    monkeypatch.setattr(settings, "redis_enabled", False)
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-p17")
    monkeypatch.setattr(settings, "cricket_cache_ttl_seconds", 900)
    monkeypatch.setattr(settings, "cricket_live_max_pages", 2)
    monkeypatch.setattr(settings, "cricket_daily_hit_reserve", 15)
    monkeypatch.setattr(settings, "cricket_sync_batch_size", 2)
    cricket_cache._redis = None
    cricket_cache.clear()
    reset_quota_state()
    fixture_sync_manager.clear_local_state()
    yield
    cricket_cache._redis = None
    cricket_cache.clear()
    reset_quota_state()
    fixture_sync_manager.clear_local_state()


def test_quota_exhausted_without_current_cache_returns_200_gracefully(monkeypatch) -> None:
    """Dashboard must never return HTTP 429 when quota is exhausted; serve synced/stale or honest empty."""
    _mark_quota_exceeded("hits today exceeded hits limit")

    mock_fetch = AsyncMock(side_effect=AssertionError("Must not call upstream when breaker is active"))
    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", mock_fetch)

    client = TestClient(main_module.app)
    r_empty = client.get("/api/cricket/matches?category=live")
    assert r_empty.status_code == 200
    body = r_empty.json()
    assert body["quota_exceeded"] is True
    assert body["stale"] is True
    assert body["matches"] == []
    assert "quota" in body["message"].lower()
    assert mock_fetch.await_count == 0

    # Now populate background-synced fixture store -> dashboard serves cached matches with HTTP 200
    fixture_sync_manager._fixtures["sync-live-1"] = {
        "id": "sync-live-1",
        "name": "India vs Australia, 1st T20I, Australia tour of India 2027",
        "series": "Australia tour of India 2027",
        "format": "t20",
        "scope": "international",
        "status": "live",
        "status_text": "India opt to bat",
        "date": "2026-12-26",
        "date_gmt": "2026-12-26T13:30:00",
        "teams": ["India", "Australia"],
        "scores": [],
        "is_demo": False,
    }
    r_fallback = client.get("/api/cricket/matches?category=live")
    assert r_fallback.status_code == 200
    fb = r_fallback.json()
    assert fb["quota_exceeded"] is True
    assert fb["total"] == 1
    assert fb["matches"][0]["id"] == "sync-live-1"
    assert mock_fetch.await_count == 0


def test_dashboard_skips_redundant_upcoming_calls_when_synced_fixtures_exist(monkeypatch) -> None:
    fixture_sync_manager._fixtures["sync-up-1"] = {
        "id": "sync-up-1",
        "name": "Services vs Haryana, Vijay Hazare Trophy Elite 2026-27",
        "series": "Vijay Hazare Trophy Elite 2026-27",
        "format": "odi",
        "scope": "domestic",
        "status": "upcoming",
        "status_text": "Match not started",
        "date": "2099-01-10",
        "date_gmt": "2099-01-10T03:30:00",
        "teams": ["Services", "Haryana"],
        "scores": [],
        "is_demo": False,
    }

    calls: list[str] = []

    async def fake_fetch(url, _params, **_kwargs):
        calls.append(url.rsplit("/", 1)[-1])
        return {"info": {"totalRows": 0}, "data": []}

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_fetch)

    res = asyncio.run(fetch_external_matches(category="upcoming"))
    assert calls == ["currentMatches"]
    assert res["total"] == 1
    assert res["matches"][0]["id"] == "sync-up-1"


def test_concurrent_visitors_coalesce_to_single_current_matches_call(monkeypatch) -> None:
    calls = 0

    async def slow_fetch(url, _params, **_kwargs):
        nonlocal calls
        if url.endswith("/currentMatches"):
            calls += 1
            await asyncio.sleep(0.05)
            return {
                "info": {"totalRows": 1},
                "data": [
                    {
                        "id": "c-1",
                        "name": "India vs England, 1st Test, England tour of India 2027",
                        "matchType": "test",
                        "status": "Day 1: Lunch",
                        "matchStarted": True,
                        "matchEnded": False,
                        "teams": ["India", "England"],
                    }
                ],
            }
        return {"info": {"totalRows": 0}, "data": []}

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", slow_fetch)
    fixture_sync_manager._fixtures["seed"] = {
        "id": "seed",
        "name": "Seed Match",
        "series": "Ranji Trophy 2027",
        "format": "test",
        "scope": "domestic",
        "status": "upcoming",
        "date": "2099-01-01",
        "date_gmt": "2099-01-01T04:00:00",
        "is_demo": False,
    }

    async def run():
        return await asyncio.gather(*[fetch_external_matches(category="live") for _ in range(6)])

    results = asyncio.run(run())
    assert calls == 1
    assert all(r["total"] == 1 for r in results)


def test_background_sync_refreshes_current_matches_and_respects_quota(monkeypatch) -> None:
    seen: list[str] = []

    async def fake_fetch(url, _params, **_kwargs):
        ep = url.rsplit("/", 1)[-1]
        seen.append(ep)
        if ep == "currentMatches":
            return {
                "info": {"totalRows": 1, "hitsToday": 10, "hitsLimit": 100},
                "data": [
                    {
                        "id": "live-bg-1",
                        "name": "Team A vs Team B, Big Bash League 2027",
                        "matchType": "t20",
                        "status": "Live",
                        "matchStarted": True,
                        "matchEnded": False,
                        "teams": ["Team A", "Team B"],
                    }
                ],
            }
        if ep == "series":
            return {"info": {"totalRows": 0, "hitsToday": 11, "hitsLimit": 100}, "data": []}
        return {"info": {"totalRows": 0}, "data": []}

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_fetch)
    mgr = FixtureSyncManager()
    out = asyncio.run(mgr.run_sync_cycle())
    assert out["ran"] is True
    assert "currentMatches" in seen
    assert cricket_cache.get("cricapi:currentMatches") is not None
    assert "live-bg-1" in mgr._fixtures


def test_adaptive_throttling_and_auto_resume_after_quota_reset(monkeypatch) -> None:
    from app.services.cricket_provider import record_quota_usage_from_payload

    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_sync_interval_seconds", 900)
    monkeypatch.setattr(settings, "cricket_sync_batch_size", 4)
    monkeypatch.setattr(settings, "cricket_daily_hit_reserve", 15)

    mgr = FixtureSyncManager()

    # Normal quota (70 remaining > reserve + 25)
    record_quota_usage_from_payload({"info": {"hitsToday": 30, "hitsLimit": 100}})
    assert mgr._effective_batch_size() == 4
    assert mgr._next_sleep_seconds() == 900

    # Low quota (30 remaining <= 40) -> throttle batch to 1 and double interval
    record_quota_usage_from_payload({"info": {"hitsToday": 70, "hitsLimit": 100}})
    assert mgr._effective_batch_size() == 1
    assert mgr._next_sleep_seconds() == 1800

    # Exhausted / reserve reached (15 remaining <= 15) -> pause sync & back off to 1 hour
    record_quota_usage_from_payload({"info": {"hitsToday": 85, "hitsLimit": 100}})
    assert mgr._effective_batch_size() == 0
    assert mgr._next_sleep_seconds() == 3600
    paused = asyncio.run(mgr.run_sync_cycle())
    assert paused["ran"] is False
    assert mgr._meta["sync_paused_reason"] is not None

    # Simulate quota reset on new day -> sync clears pause reason and auto-resumes!
    reset_quota_state()
    record_quota_usage_from_payload({"info": {"hitsToday": 2, "hitsLimit": 100}})

    async def fake_resume(url, _params, **_kwargs):
        if url.endswith("/currentMatches"):
            return {"info": {"totalRows": 0, "hitsToday": 3, "hitsLimit": 100}, "data": []}
        return {"info": {"totalRows": 0, "hitsToday": 4, "hitsLimit": 100}, "data": []}

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_resume)
    resumed = asyncio.run(mgr.run_sync_cycle())
    assert resumed["ran"] is True
    assert mgr._meta["sync_paused_reason"] is None
    assert resumed["status"]["last_success_at"] is not None
    assert resumed["status"]["next_sync_interval_seconds"] == 900
    assert resumed["status"]["effective_batch_size"] == 4


def test_proactive_breaker_trips_at_limit_and_status_reports_redis_reason() -> None:
    from app.services.cricket_provider import get_quota_status, record_quota_usage_from_payload

    # Hitting 100/100 on a 200 OK response immediately trips the breaker to prevent 101-114 overshoot.
    record_quota_usage_from_payload({"info": {"hitsToday": 100, "hitsLimit": 100}})
    qs = get_quota_status()
    assert qs["quota_exceeded"] is True
    assert qs["hits_remaining"] == 0

    client = TestClient(main_module.app)
    status = client.get("/api/cricket/status").json()
    assert status["cache_backend"] == "memory"
    assert status["cache_fallback_reason"] == "redis_disabled"


def test_same_day_cooldown_expiry_keeps_breaker_active_and_next_utc_day_resets(monkeypatch) -> None:
    """Cooldown expiry must not wipe same-day hits_today=100; new UTC day auto-clears breaker."""
    from datetime import datetime, timedelta, timezone
    from app.services import cricket_provider as cp

    cp.record_quota_usage_from_payload({"info": {"hitsToday": 100, "hitsLimit": 100}})
    assert cp._is_quota_breaker_active() is True

    # Force local cooldown timer to appear expired on the SAME UTC day.
    cp._quota_state["cooldown_until"] = 0.0
    assert cp._is_quota_breaker_active() is True
    assert cp.get_quota_status()["hits_today"] == 100

    # Simulate the clock rolling to the next UTC day -> breaker auto-clears.
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    cp._quota_usage["date_utc"] = yesterday
    assert cp._is_quota_breaker_active() is False
    assert cp.get_quota_status()["quota_exceeded"] is False
    assert cp.get_quota_status()["hits_today"] == 0


def test_scorecard_blocks_upstream_when_remaining_budget_below_cost(monkeypatch) -> None:
    """A 10-hit scorecard call must not push 95/100 usage over the daily 100-hit limit."""
    from app.services.cricket_provider import fetch_external_match_detail, record_quota_usage_from_payload

    record_quota_usage_from_payload({"info": {"hitsToday": 95, "hitsLimit": 100}})
    mock_fetch = AsyncMock(side_effect=AssertionError("Must not call scorecard when only 5 hits remain"))
    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", mock_fetch)

    with pytest.raises(QuotaExceededError):
        asyncio.run(fetch_external_match_detail("match-95"))
    assert mock_fetch.await_count == 0


def test_provider_15min_cooldown_blocks_calls_preserves_cache_and_resumes_after_expiry(monkeypatch) -> None:
    """CricAPI 'Blocked for 15 minutes' trips temporary cooldown separately from daily quota."""
    import httpx
    from unittest.mock import MagicMock
    from app.services import cricket_provider as cp

    # Seed a cached fixture that must remain served during cooldown.
    fixture_sync_manager._fixtures["cached-cd-1"] = {
        "id": "cached-cd-1",
        "name": "India vs New Zealand, 1st ODI",
        "series": "New Zealand tour of India 2027",
        "format": "odi",
        "scope": "international",
        "status": "upcoming",
        "date": "2099-02-01",
        "date_gmt": "2099-02-01T08:00:00",
        "teams": ["India", "New Zealand"],
        "scores": [],
        "is_demo": False,
    }

    call_count = 0

    class FakeResp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"status": "failure", "reason": "Blocked for 15 minutes"}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            nonlocal call_count
            call_count += 1
            return FakeResp()

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)

    # First call hits provider and receives 'Blocked for 15 minutes' -> trips cooldown!
    client = TestClient(main_module.app)
    r1 = client.get("/api/cricket/matches?category=upcoming")
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["cooldown_active"] is True
    assert b1["quota_exceeded"] is False
    assert b1["provider_available"] is False
    assert b1["total"] == 1
    assert b1["matches"][0]["id"] == "cached-cd-1"
    assert call_count == 1

    # Status endpoint distinguishes cooldown from daily quota.
    st = client.get("/api/cricket/status").json()
    assert st["provider_available"] is False
    assert st["quota"]["quota_exceeded"] is False
    assert st["cooldown"]["cooldown_active"] is True
    assert 800 <= st["cooldown"]["cooldown_remaining_seconds"] <= 900
    assert st["sync"]["sync_state"] == "cooldown"
    assert st["cache_backend"] == "memory"
    assert st["cache_fallback_reason"] == "redis_disabled"

    # Second call while cooldown is active MUST NOT hit provider again!
    r2 = client.get("/api/cricket/matches?category=upcoming")
    assert r2.status_code == 200
    assert r2.json()["cooldown_active"] is True
    assert call_count == 1

    # Background sync also refuses to call upstream during cooldown.
    sync_blocked = asyncio.run(fixture_sync_manager.run_sync_cycle())
    assert sync_blocked["ran"] is False
    assert "cooldown" in sync_blocked["reason"].lower()
    assert call_count == 1

    # Expire the cooldown -> provider becomes available and sync auto-resumes!
    cp._provider_cooldown["until_epoch"] = 0.0
    assert cp.is_provider_available() == (True, None)

    async def fake_ok(url, _params, **_kwargs):
        return {"info": {"totalRows": 0, "hitsToday": 5, "hitsLimit": 100}, "data": []}

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_ok)
    resumed = asyncio.run(fixture_sync_manager.run_sync_cycle())
    assert resumed["ran"] is True
    assert resumed["status"]["sync_paused_reason"] is None
    assert resumed["status"]["sync_state"] == "active"
    assert resumed["status"]["last_success_at"] is not None


def test_stale_daily_quota_pause_reason_detected_and_cleared_on_resume(monkeypatch) -> None:
    """When quota_exceeded is false and no cooldown is active, stale pause reason is surfaced honestly."""
    fixture_sync_manager._meta["sync_paused_reason"] = (
        "Daily CricketData.org API quota reached (100 hits/day)."
    )
    fixture_sync_manager._meta["last_error"] = "External API error: Blocked for 15 minutes"

    st = fixture_sync_manager.get_sync_status()
    assert st["provider_available"] is True
    assert st["sync_state"] == "ready_to_resume"
    assert st["stale_pause_reason"] is True
    assert st["can_resume"] is True

    async def fake_resume(url, _params, **_kwargs):
        return {"info": {"totalRows": 0, "hitsToday": 12, "hitsLimit": 100}, "data": []}

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_resume)
    out = asyncio.run(fixture_sync_manager.run_sync_cycle())
    assert out["ran"] is True
    assert out["status"]["sync_paused_reason"] is None
    assert out["status"]["stale_pause_reason"] is False
    assert out["status"]["sync_state"] == "active"
    assert out["status"]["last_error"] is None
    assert out["status"]["last_success_at"] is not None


def test_concurrent_background_sync_and_dashboard_coalesce_current_matches(monkeypatch) -> None:
    """Simultaneous background sync and dashboard requests share one /currentMatches upstream call."""
    current_calls = 0

    async def slow_fetch(url, _params, **_kwargs):
        nonlocal current_calls
        if url.endswith("/currentMatches"):
            current_calls += 1
            await asyncio.sleep(0.05)
            return {
                "info": {"totalRows": 1, "hitsToday": 20, "hitsLimit": 100},
                "data": [
                    {
                        "id": "shared-live-1",
                        "name": "India vs South Africa, 1st T20I",
                        "matchType": "t20",
                        "status": "Live",
                        "matchStarted": True,
                        "matchEnded": False,
                        "teams": ["India", "South Africa"],
                    }
                ],
            }
        return {"info": {"totalRows": 0, "hitsToday": 21, "hitsLimit": 100}, "data": []}

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", slow_fetch)
    fixture_sync_manager._fixtures["seed-shared"] = {
        "id": "seed-shared",
        "name": "Seed Match",
        "series": "Ranji Trophy 2027",
        "format": "test",
        "scope": "domestic",
        "status": "upcoming",
        "date": "2099-01-01",
        "date_gmt": "2099-01-01T04:00:00",
        "is_demo": False,
    }

    async def run():
        return await asyncio.gather(
            fixture_sync_manager.run_sync_cycle(),
            fetch_external_matches(category="live"),
            fetch_external_matches(category="live"),
        )

    sync_res, dash_1, dash_2 = asyncio.run(run())
    assert current_calls == 1
    assert sync_res["ran"] is True
    assert dash_1["total"] == 1
    assert dash_2["total"] == 1
    assert dash_1["matches"][0]["id"] == "shared-live-1"
    assert "shared-live-1" in fixture_sync_manager._fixtures


def test_last_success_at_recorded_even_when_cycle_pauses_at_daily_reserve(monkeypatch) -> None:
    """If a cycle successfully syncs fixtures and then hits the 15-hit reserve, last_success_at must be set."""
    from app.services.cricket_provider import record_quota_usage_from_payload

    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_daily_hit_reserve", 15)
    record_quota_usage_from_payload({"info": {"hitsToday": 84, "hitsLimit": 100}})

    async def fake_reserve_hit(url, _params, **_kwargs):
        if url.endswith("/currentMatches"):
            # Uses 1 hit -> drops remaining from 16 to 15 (exactly hitting the reserve).
            payload = {
                "info": {"totalRows": 1, "hitsToday": 85, "hitsLimit": 100},
                "data": [
                    {
                        "id": "reserve-live-1",
                        "name": "Australia vs England, 2nd Test",
                        "matchType": "test",
                        "status": "Live",
                        "matchStarted": True,
                        "matchEnded": False,
                        "teams": ["Australia", "England"],
                    }
                ],
            }
            record_quota_usage_from_payload(payload)
            return payload
        raise AssertionError(f"Should not call {url} once 15-hit reserve is reached")

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_reserve_hit)
    mgr = FixtureSyncManager()
    out = asyncio.run(mgr.run_sync_cycle())

    assert out["ran"] is True
    assert out["status"]["last_success_at"] is not None
    assert out["status"]["fixtures_total"] == 1
    assert "reserve" in (out["status"]["sync_paused_reason"] or "").lower()
    assert out["status"]["sync_state"] == "reserve_paused"

    # Existing synced fixture must remain served without calling upstream while paused.
    fixture_sync_manager._fixtures.update(mgr._fixtures)
    res = asyncio.run(fetch_external_matches(category="live"))
    assert res["total"] == 1
    assert res["matches"][0]["id"] == "reserve-live-1"
