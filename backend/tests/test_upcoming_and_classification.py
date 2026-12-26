"""Tests for upcoming fixtures (/matches), domestic/international/unknown classification, and IST counts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import config
from app.services.cricket_provider import (
    IST,
    QuotaExceededError,
    _classify_scope,
    _filter_matches,
    _normalize_cricapi_match,
    cricket_cache,
    reset_quota_state,
)


@pytest.fixture(autouse=True)
def _reset_cache(monkeypatch):
    settings = config.get_settings()
    monkeypatch.setattr(settings, "redis_enabled", False)
    cricket_cache._redis = None
    cricket_cache.clear()
    reset_quota_state()
    from app.services.fixture_sync import fixture_sync_manager
    fixture_sync_manager.clear_local_state()
    yield
    cricket_cache._redis = None
    cricket_cache.clear()
    reset_quota_state()
    fixture_sync_manager.clear_local_state()


@pytest.mark.parametrize(
    "name,series,match_type,expected",
    [
        ("Services vs Haryana, Group B, Vijay Hazare Trophy Elite 2026-27", "Vijay Hazare Trophy Elite 2026-27", "odi", "domestic"),
        ("Mumbai vs Hyderabad, Group B, Vijay Hazare Trophy Elite 2026-27", "Vijay Hazare Trophy Elite 2026-27", "odi", "domestic"),
        ("Nagaland vs Mizoram, Plate, Vijay Hazare Trophy Plate 2026", "Vijay Hazare Trophy Plate 2026", "odi", "domestic"),
        ("Karnataka vs Tamil Nadu", "Ranji Trophy 2026-27", "test", "domestic"),
        ("Mumbai vs Baroda", "Syed Mushtaq Ali Trophy 2026", "t20", "domestic"),
        ("CSK vs MI", "Indian Premier League 2026", "t20", "franchise"),
        ("RCB-W vs MI-W", "Women's Premier League 2026", "t20", "franchise"),
        ("Adelaide Strikers vs Sydney Thunder", "Big Bash League 2026-27", "t20", "franchise"),
        ("Lahore Qalandars vs Karachi Kings", "Pakistan Super League 2026", "t20", "franchise"),
        ("Abu Dhabi Knight Riders vs Gulf Giants, Final", "International League T20 2026", "t20", "franchise"),
        ("India vs Sri Lanka, 1st T20I", "Sri Lanka tour of India, 2026", "t20", "international"),
        ("New Zealand Women vs Bangladesh Women, 3rd ODI", "Bangladesh Women tour of New Zealand 2026", "unknown", "international"),
        ("Canada vs Uganda, 28th Match", "ICC Cricket World Cup Qualifier Play-off 2026", "t20", "international"),
        ("Thailand vs Philippines, Final", "Thailand T20I Tri-Series, 2026", "t20", "international"),
        ("Sri Lanka Women U19 vs India Women U19, Final", "ACC Womens U19 Asia Cup 2026", "t20", "international"),
        ("Alpha XI vs Beta XI", "Mystery Cup 2026", "odi", "unknown"),
        ("Red Team vs Blue Team", "Club Challenge", "t20", "unknown"),
    ],
)
def test_scope_classification_rules(name: str, series: str, match_type: str, expected: str) -> None:
    assert _classify_scope(name, series, match_type) == expected


def test_ist_today_detection_and_future_fixture_detection() -> None:
    # 2026-12-23T20:00:00Z == 2026-12-24 01:30:00 IST (belongs to Today in Asia/Kolkata!)
    ist_today_match = _normalize_cricapi_match(
        {
            "id": "ist-today-1",
            "name": "Early Morning Match, Big Bash League 2026-27",
            "matchType": "t20",
            "status": "Match not started",
            "matchStarted": False,
            "matchEnded": False,
            "date": "2026-12-23",
            "dateTimeGMT": "2026-12-23T20:00:00Z",
            "teams": ["A", "B"],
        }
    )
    assert ist_today_match["date_ist"] == "2026-12-24"
    today_matches = _filter_matches([ist_today_match], category="today", today_ist="2026-12-24")
    assert [m["id"] for m in today_matches] == ["ist-today-1"]

    future_dt = (datetime.now(timezone.utc) + timedelta(days=5)).replace(microsecond=0)
    future_match = _normalize_cricapi_match(
        {
            "id": "future-1",
            "name": "India vs Australia, 1st T20I, Australia tour of India 2027",
            "matchType": "t20",
            "status": "Match not started",
            "matchStarted": False,
            "matchEnded": False,
            "date": future_dt.date().isoformat(),
            "dateTimeGMT": future_dt.isoformat().replace("+00:00", ""),
            "teams": ["India", "Australia"],
        }
    )
    assert future_match["status"] == "upcoming"
    assert future_match["scope"] == "international"


def test_upcoming_merged_deduplicated_and_counts_consistent(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-upcoming")

    today_ist = datetime.now(IST).date()
    future_date = (today_ist + timedelta(days=4)).isoformat()

    async def fake_fetch(url, params, **_kwargs):
        if url.endswith("/currentMatches"):
            return {
                "info": {"totalRows": 2},
                "data": [
                    {
                        "id": "vh-live-1",
                        "name": "Services vs Haryana, Group B, Vijay Hazare Trophy Elite 2026-27",
                        "matchType": "odi",
                        "status": "Haryana opt to bowl",
                        "matchStarted": True,
                        "matchEnded": False,
                        "date": today_ist.isoformat(),
                        "dateTimeGMT": f"{today_ist.isoformat()}T03:30:00",
                        "teams": ["Services", "Haryana"],
                    },
                    {
                        "id": "done-1",
                        "name": "India vs Sri Lanka, 1st T20I, Sri Lanka tour of India, 2026",
                        "matchType": "t20",
                        "status": "India won by 5 wickets",
                        "matchStarted": True,
                        "matchEnded": True,
                        "date": "2026-12-20",
                        "dateTimeGMT": "2026-12-20T13:30:00",
                        "teams": ["India", "Sri Lanka"],
                    },
                ],
            }
        if url.endswith("/matches"):
            offset = params.get("offset", 0)
            if offset == 0:
                return {
                    "info": {"totalRows": 27},
                    "data": [
                        # Duplicate of vh-live-1 should be removed (currentMatches wins)
                        {
                            "id": "vh-live-1",
                            "name": "Services vs Haryana, Group B, Vijay Hazare Trophy Elite 2026-27",
                            "matchType": "odi",
                            "status": "Match not started",
                            "matchStarted": False,
                            "matchEnded": False,
                            "date": today_ist.isoformat(),
                            "dateTimeGMT": f"{today_ist.isoformat()}T03:30:00",
                            "teams": ["Services", "Haryana"],
                        },
                        {
                            "id": "up-vh-1",
                            "name": "Tbc vs Tbc, Final, Vijay Hazare Trophy Elite 2026-27",
                            "matchType": "odi",
                            "status": f"Match starts at {future_date}, 03:30 GMT",
                            "matchStarted": False,
                            "matchEnded": False,
                            "date": future_date,
                            "dateTimeGMT": f"{future_date}T03:30:00",
                            "series_id": "b93ffb2e-968b-4940-bd81-969b2e650678",
                            "teams": ["Tbc", "Tbc"],
                        },
                    ]
                    + [
                        {
                            "id": f"past-{i}",
                            "name": f"Old Match {i}",
                            "matchType": "t20",
                            "status": "Team A won",
                            "matchStarted": True,
                            "matchEnded": True,
                            "date": "2026-12-10",
                            "teams": ["Team A", "Team B"],
                        }
                        for i in range(23)
                    ],
                }
            return {
                "info": {"totalRows": 27},
                "data": [
                    {
                        "id": "up-unk-1",
                        "name": "Alpha XI vs Beta XI, Regional Cup",
                        "matchType": "odi",
                        "status": f"Match starts at {future_date}, 08:00 GMT",
                        "matchStarted": False,
                        "matchEnded": False,
                        "date": future_date,
                        "dateTimeGMT": f"{future_date}T08:00:00",
                        "teams": ["Alpha XI", "Beta XI"],
                    },
                ],
            }
        if url.endswith("/series"):
            return {"info": {"totalRows": 0}, "data": []}
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_fetch)
    client = TestClient(main_module.app)

    all_resp = client.get("/api/cricket/matches?category=all").json()
    assert all_resp["upcoming_available"] is True
    assert all_resp["counts"] == {
        "all": 4,
        "live": 1,
        "today": 1,
        "upcoming": 2,
        "completed": 1,
    }
    by_id = {m["id"]: m for m in all_resp["matches"]}
    assert by_id["vh-live-1"]["scope"] == "domestic"
    assert by_id["vh-live-1"]["status"] == "live"
    assert by_id["up-vh-1"]["scope"] == "domestic"
    assert by_id["up-vh-1"]["series_id"] == "b93ffb2e-968b-4940-bd81-969b2e650678"
    assert by_id["up-unk-1"]["scope"] == "unknown"
    assert by_id["done-1"]["scope"] == "international"

    # Filter consistency checks
    up_dom = client.get("/api/cricket/matches?category=upcoming&scope=domestic").json()
    assert [m["id"] for m in up_dom["matches"]] == ["up-vh-1"]
    assert up_dom["counts"]["upcoming"] == 1

    up_unk = client.get("/api/cricket/matches?category=upcoming&scope=unknown").json()
    assert [m["id"] for m in up_unk["matches"]] == ["up-unk-1"]


def test_empty_upcoming_fixtures_returns_honest_message(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-empty-up")

    async def fake_fetch(url, _params, **_kwargs):
        if url.endswith(("/matches", "/series")):
            return {"info": {"totalRows": 0}, "data": []}
        return {"info": {"totalRows": 0}, "data": []}

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_fetch)
    client = TestClient(main_module.app)

    resp = client.get("/api/cricket/matches?category=upcoming")
    assert resp.status_code == 200
    body = resp.json()
    assert body["counts"]["upcoming"] == 0
    assert body["upcoming_available"] is False
    assert "no genuine upcoming fixtures" in body["message"].lower()


def test_cached_stale_scopes_reclassified_and_quota_graceful(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-stale-vh")

    # Simulate old cached entry with wrong scope="international"
    cricket_cache.set(
        "cricapi:currentMatches",
        [
            {
                "id": "old-vh",
                "name": "Mumbai vs Hyderabad, Group B, Vijay Hazare Trophy Elite 2026-27",
                "series": "Vijay Hazare Trophy Elite 2026-27",
                "format": "odi",
                "scope": "international",
                "status": "live",
                "status_text": "Mumbai opt to bowl",
                "date": "2026-12-24",
                "date_gmt": "2026-12-24T03:30:00",
                "teams": ["Mumbai", "Hyderabad"],
                "scores": [],
                "is_demo": False,
            }
        ],
        ttl_seconds=300,
    )

    mock_fetch = AsyncMock(side_effect=QuotaExceededError("Daily quota reached."))
    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", mock_fetch)

    client = TestClient(main_module.app)
    resp = client.get("/api/cricket/matches?category=all")
    assert resp.status_code == 200
    body = resp.json()
    assert body["quota_exceeded"] is True
    assert body["matches"][0]["scope"] == "domestic"


def test_international_upcoming_from_series_info_with_cap_and_dedup(monkeypatch) -> None:
    """When /matches only returns domestic fixtures, /series + /series_info add international ones."""
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-intl-series")

    today_ist = datetime.now(IST).date()
    d_dom = (today_ist + timedelta(days=3)).isoformat()
    d_s1 = (today_ist + timedelta(days=10)).isoformat()
    d_s2 = (today_ist + timedelta(days=20)).isoformat()
    d_s3 = (today_ist + timedelta(days=30)).isoformat()
    d_s4 = (today_ist + timedelta(days=40)).isoformat()
    series_info_calls: list[str] = []

    async def fake_fetch(url, params, **_kwargs):
        if url.endswith("/currentMatches"):
            return {"info": {"totalRows": 0}, "data": []}
        if url.endswith("/matches"):
            return {
                "info": {"totalRows": 1},
                "data": [
                    {
                        "id": "dom-vh-1",
                        "name": "Gujarat vs Mumbai, Group B, Vijay Hazare Trophy Elite 2026-27",
                        "matchType": "odi",
                        "status": f"Match starts at {d_dom}, 03:30 GMT",
                        "matchStarted": False,
                        "matchEnded": False,
                        "date": d_dom,
                        "dateTimeGMT": f"{d_dom}T03:30:00",
                        "teams": ["Gujarat", "Mumbai"],
                    }
                ],
            }
        if url.endswith("/series"):
            return {
                "info": {"totalRows": 6},
                "data": [
                    # Should be skipped (domestic)
                    {"id": "s-wpl", "name": "Women's Premier League 2027", "startDate": d_s1, "matches": 22},
                    # Duplicate name entry — should only fetch once
                    {"id": "s-zim-1", "name": "Zimbabwe tour of India, 2027", "startDate": d_s1, "matches": 3},
                    {"id": "s-zim-dup", "name": "Zimbabwe tour of India, 2027", "startDate": d_s1, "matches": 3},
                    # 2nd and 3rd soonest international series
                    {"id": "s-aus", "name": "Australia tour of India, 2027", "startDate": d_s2, "matches": 5},
                    {"id": "s-wc", "name": "ICC Under 19 Women's T20 World Cup 2027", "startDate": d_s3, "matches": 41},
                    # 4th should NOT be fetched due to MAX_INTERNATIONAL_SERIES_INFO=3
                    {"id": "s-later", "name": "Pakistan tour of England 2027", "startDate": d_s4, "matches": 5},
                ],
            }
        if url.endswith("/series_info"):
            sid = params.get("id")
            series_info_calls.append(sid)
            return {
                "data": {
                    "info": {"id": sid, "name": f"Series {sid}"},
                    "matchList": [
                        {
                            "id": f"intl-{sid}-1",
                            "name": (
                                "India vs Zimbabwe, 1st ODI"
                                if sid == "s-zim-1"
                                else "India vs Australia, 1st Test"
                                if sid == "s-aus"
                                else "India U19 vs SA U19, 1st Match"
                            ),
                            "matchType": "odi" if sid == "s-zim-1" else "test" if sid == "s-aus" else "t20",
                            "status": "Match not started",
                            "matchStarted": False,
                            "matchEnded": False,
                            "date": d_s1 if sid == "s-zim-1" else d_s2 if sid == "s-aus" else d_s3,
                            "dateTimeGMT": f"{d_s1 if sid == 's-zim-1' else d_s2 if sid == 's-aus' else d_s3}T08:00:00",
                            "series_name": (
                                "Zimbabwe tour of India, 2027"
                                if sid == "s-zim-1"
                                else "Australia tour of India, 2027"
                                if sid == "s-aus"
                                else "ICC Under 19 Women's T20 World Cup 2027"
                            ),
                            "teams": ["India", "Opponent"],
                        }
                    ],
                }
            }
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_fetch)
    client = TestClient(main_module.app)

    all_up = client.get("/api/cricket/matches?category=upcoming").json()
    assert series_info_calls == ["s-zim-1", "s-aus", "s-wc"]
    assert all_up["counts"]["upcoming"] == 4
    assert all_up["upcoming_available"] is True

    intl_up = client.get("/api/cricket/matches?category=upcoming&scope=international").json()
    assert len(intl_up["matches"]) == 3
    assert {m["id"] for m in intl_up["matches"]} == {"intl-s-zim-1-1", "intl-s-aus-1", "intl-s-wc-1"}
    assert all(m["scope"] == "international" for m in intl_up["matches"])

    dom_up = client.get("/api/cricket/matches?category=upcoming&scope=domestic").json()
    assert [m["id"] for m in dom_up["matches"]] == ["dom-vh-1"]
    assert dom_up["matches"][0]["scope"] == "domestic"
