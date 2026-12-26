"""Regression tests for rolling fixture sync, quota reserve, distributed locking, and 4-way scopes."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import config
from app.services.cricket_provider import (
    IST,
    _classify_scope,
    _filter_matches,
    _normalize_status,
    cricket_cache,
    get_quota_status,
    record_quota_usage_from_payload,
    reset_quota_state,
)
from app.services.fixture_sync import (
    REDIS_SYNC_LOCK_KEY,
    FixtureSyncManager,
    fixture_sync_manager,
)


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    settings = config.get_settings()
    monkeypatch.setattr(settings, "redis_enabled", False)
    monkeypatch.setattr(settings, "cricket_api_key", "test-sync-key")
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


def test_four_way_scope_classification_and_status_edge_cases() -> None:
    assert _classify_scope("MI vs CSK", "Indian Premier League 2027") == "franchise"
    assert _classify_scope("ADKR vs GG", "International League T20 2026") == "franchise"
    assert _classify_scope("Team A vs Team B", "SA20 2027") == "franchise"
    assert _classify_scope("Mumbai vs Hyderabad", "Vijay Hazare Trophy Elite 2026-27", "odi") == "domestic"
    assert _classify_scope("Karnataka vs TN", "Ranji Trophy 2026-27", "test") == "domestic"
    assert _classify_scope("India vs Australia, 1st Test", "Australia tour of India, 2027") == "international"
    assert _classify_scope("Mystery A vs Mystery B", "Local Cup", "odi") == "unknown"

    assert _normalize_status("Match postponed due to rain", False, False) == "upcoming"
    assert _normalize_status("Match rescheduled to Jan 10", False, False) == "upcoming"
    assert _normalize_status("Match abandoned without a ball bowled", False, False) == "completed"
    assert _normalize_status("Match cancelled", False, False) == "completed"


def test_today_includes_upcoming_live_and_completed_ist() -> None:
    today_ist = "2026-12-24"
    matches = [
        {"id": "t-up", "status": "upcoming", "date_ist": today_ist, "date_gmt": "2026-12-24T13:30:00Z", "scope": "international", "format": "t20"},
        {"id": "t-live", "status": "live", "date_ist": today_ist, "date_gmt": "2026-12-24T03:30:00Z", "scope": "domestic", "format": "odi"},
        {"id": "t-done", "status": "completed", "date_ist": today_ist, "date_gmt": "2026-12-24T01:00:00Z", "scope": "franchise", "format": "t20"},
        {"id": "y-done", "status": "completed", "date_ist": "2026-12-23", "date_gmt": "2026-12-23T08:00:00Z", "scope": "domestic", "format": "odi"},
    ]
    today_ids = [m["id"] for m in _filter_matches(matches, category="today", today_ist=today_ist)]
    assert set(today_ids) == {"t-up", "t-live", "t-done"}


def test_rolling_sync_discovers_beyond_three_series_across_cycles(monkeypatch) -> None:
    today_ist = datetime.now(IST).date()
    d0 = today_ist.isoformat()
    d1 = (today_ist + timedelta(days=5)).isoformat()
    d2 = (today_ist + timedelta(days=10)).isoformat()
    d3 = (today_ist + timedelta(days=15)).isoformat()

    series_rows = [
        {"id": "s1", "name": "Zimbabwe tour of India, 2027", "startDate": d0, "endDate": d1, "matches": 3},
        {"id": "s2", "name": "Women's Premier League 2027", "startDate": d1, "matches": 22},
        {"id": "s3", "name": "Ranji Trophy 2026-27", "startDate": d2, "matches": 10},
        {"id": "s4", "name": "Australia tour of India, 2027", "startDate": d3, "matches": 5},
    ]

    async def fake_fetch(url, params, **_kwargs):
        if url.endswith("/currentMatches"):
            return {"info": {"totalRows": 0, "hitsToday": 9, "hitsLimit": 100}, "data": []}
        if url.endswith("/series"):
            return {"info": {"totalRows": 4, "hitsToday": 10, "hitsLimit": 100}, "data": series_rows}
        if url.endswith("/series_info"):
            sid = params["id"]
            s = next(x for x in series_rows if x["id"] == sid)
            return {
                "info": {"hitsToday": 12, "hitsLimit": 100},
                "data": {
                    "info": {"id": sid, "name": s["name"]},
                    "matchList": [
                        {
                            "id": f"m-{sid}-1",
                            "name": f"Team A vs Team B, {s['name']}",
                            "matchType": "t20",
                            "status": "Match not started",
                            "matchStarted": False,
                            "matchEnded": False,
                            "date": s["startDate"],
                            "dateTimeGMT": f"{s['startDate']}T10:00:00",
                            "teams": ["Team A", "Team B"],
                        }
                    ],
                },
            }
        raise AssertionError(f"Unexpected url: {url}")

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_fetch)
    mgr = FixtureSyncManager()

    # Cycle 1: batch_size=2 syncs active s1 + soonest s2 (s3 & s4 remain pending)
    c1 = asyncio.run(mgr.run_sync_cycle())
    assert c1["ran"] is True
    assert c1["series_synced_now"] == ["s1", "s2"]
    assert c1["status"]["series_discovered"] == 4
    assert c1["status"]["series_synced"] == 2
    assert c1["status"]["series_pending"] == 2
    assert c1["status"]["coverage_complete"] is False

    # Cycle 2: rotates cleanly to s3 & s4 (no fixed top-3 restriction!)
    c2 = asyncio.run(mgr.run_sync_cycle())
    assert c2["ran"] is True
    assert c2["series_synced_now"] == ["s3", "s4"]
    assert c2["status"]["series_synced"] == 4
    assert c2["status"]["series_pending"] == 0
    assert c2["status"]["coverage_by_scope"] == {
        "international": 2,
        "domestic": 1,
        "franchise": 1,
        "unknown": 0,
    }


def test_quota_reserve_pauses_background_sync_and_preserves_fixtures(monkeypatch) -> None:
    mgr = FixtureSyncManager()
    mgr._fixtures["existing-1"] = {
        "id": "existing-1",
        "name": "Existing Match, Vijay Hazare Trophy Elite 2026-27",
        "series": "Vijay Hazare Trophy Elite 2026-27",
        "status": "upcoming",
        "scope": "domestic",
    }
    record_quota_usage_from_payload({"info": {"hitsToday": 86, "hitsLimit": 100}})
    assert get_quota_status()["hits_remaining"] == 14
    assert get_quota_status()["sync_budget_available"] is False

    res = asyncio.run(mgr.run_sync_cycle())
    assert res["ran"] is False
    assert "reserve" in res["reason"].lower()
    # Existing fixtures preserved!
    assert len(mgr.get_synced_fixtures()) == 1
    assert mgr.get_synced_fixtures()[0]["id"] == "existing-1"


def test_redis_distributed_lock_prevents_duplicate_workers(monkeypatch) -> None:
    class _FakeLockRedis:
        def __init__(self):
            self.store = {}

        def set(self, k, v, nx=False, ex=None):
            if nx and k in self.store:
                return False
            self.store[k] = v
            return True

        def get(self, k):
            return self.store.get(k)

        def delete(self, k):
            self.store.pop(k, None)

        def eval(self, _script, _numkeys, key, token):
            if self.store.get(key) == token:
                self.store.pop(key, None)
                return 1
            return 0

    fake_redis = _FakeLockRedis()
    settings = config.get_settings()
    monkeypatch.setattr(settings, "redis_enabled", True)
    cricket_cache._redis = fake_redis

    mgr = FixtureSyncManager()
    # Simulate another worker holding the distributed lock
    fake_redis.store[REDIS_SYNC_LOCK_KEY] = "other-worker-token"
    res = asyncio.run(mgr.run_sync_cycle())
    assert res["ran"] is False
    assert "another worker" in res["reason"].lower()
    assert fake_redis.store[REDIS_SYNC_LOCK_KEY] == "other-worker-token"

    # Releasing our non-owned lock must NOT remove the other worker's lock
    mgr._release_distributed_lock("wrong-token")
    assert fake_redis.store[REDIS_SYNC_LOCK_KEY] == "other-worker-token"

    # Owner release removes it cleanly
    mgr._release_distributed_lock("other-worker-token")
    assert REDIS_SYNC_LOCK_KEY not in fake_redis.store


def test_status_endpoint_exposes_sync_and_franchise_scope() -> None:
    client = TestClient(main_module.app)
    resp = client.get("/api/cricket/status")
    assert resp.status_code == 200
    body = resp.json()
    assert "franchise" in body["supported_scopes"]
    assert "sync" in body
    assert body["sync"]["daily_hit_reserve"] == 15
    assert "hits_remaining" in body["quota"]
