"""Phase 16 tests: match ID mapping, scorecard honesty/normalization, and player profile ordering."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import config
from app.services.cricket_provider import (
    _normalize_cricapi_match,
    _normalize_scorecard_innings,
    cricket_cache,
    reset_quota_state,
)


@pytest.fixture(autouse=True)
def _isolate_cache(monkeypatch):
    settings = config.get_settings()
    monkeypatch.setattr(settings, "redis_enabled", False)
    cricket_cache._redis = None
    cricket_cache.clear()
    reset_quota_state()
    yield
    cricket_cache._redis = None
    cricket_cache.clear()
    reset_quota_state()


def test_match_id_mapping_trims_and_uses_fallback() -> None:
    trimmed = _normalize_cricapi_match(
        {
            "id": "  ext-123  ",
            "name": "  India vs Australia, 1st ODI  ",
            "matchType": "odi",
            "status": "  Match not started ",
            "teams": [" India ", "Australia"],
        }
    )
    assert trimmed["id"] == "ext-123"
    assert trimmed["name"] == "India vs Australia, 1st ODI"
    assert trimmed["teams"] == ["India", "Australia"]
    # Format alone ("odi") without series/international metadata must stay "unknown"
    assert trimmed["scope"] == "unknown"
    assert trimmed["is_demo"] is False

    fallback = _normalize_cricapi_match(
        {"name": "Team X vs Team Y", "matchType": "t20", "status": "Live"},
        fallback_id="fallback-id-99",
    )
    assert fallback["id"] == "fallback-id-99"
    assert fallback["is_demo"] is False


def test_empty_scorecard_not_treated_as_available(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-p16")

    async def fake_fetch(_url, params, **_kwargs):
        mid = params.get("id")
        if mid == "empty-list":
            return {
                "data": {
                    "name": "India vs England, 2nd ODI",
                    "matchType": "odi",
                    "status": "Match starts at 14:00 GMT",
                    "scorecard": [],
                }
            }
        return {
            "data": {
                "id": "empty-inn",
                "name": "Australia vs SA, 1st Test",
                "matchType": "test",
                "status": "Day 1: Toss delayed",
                "scorecard": [{"inning": "Australia Inning 1", "batting": [], "bowling": []}],
            }
        }

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_fetch)
    client = TestClient(main_module.app)

    r1 = client.get("/api/cricket/matches/empty-list")
    assert r1.status_code == 200
    j1 = r1.json()
    assert j1["match"]["id"] == "empty-list"
    assert j1["scorecard_available"] is False
    assert "not published" in j1["message"].lower()

    r2 = client.get("/api/cricket/matches/empty-inn")
    assert r2.status_code == 200
    j2 = r2.json()
    assert j2["scorecard_available"] is False
    assert "not published" in j2["message"].lower()


def test_full_scorecard_normalization_preserves_batting_bowling_extras_totals_fow() -> None:
    raw = [
        {
            "inning": "India Inning 1",
            "batting": [
                {
                    "batsman": {"id": "vk-1", "name": "Virat Kohli"},
                    "dismissal-text": "c Carey b Starc",
                    "bowler": {"id": "ms-1", "name": "Mitchell Starc"},
                    "catcher": {"id": "ac-1", "name": "Alex Carey"},
                    "r": 82,
                    "b": 53,
                    "4s": 6,
                    "6s": 4,
                    "sr": 154.7,
                }
            ],
            "bowling": [
                {
                    "bowler": {"id": "ms-1", "name": "Mitchell Starc"},
                    "o": 4,
                    "m": 0,
                    "r": 38,
                    "w": 1,
                    "eco": 9.5,
                }
            ],
            "extras": {"r": 12, "b": 1, "lb": 4, "w": 6, "nb": 1, "p": 0},
            "totals": {"R": 185, "W": 6, "O": 20.0},
            "fallOfWickets": [
                {"score": "132/3", "batsman": {"id": "vk-1", "name": "Virat Kohli"}, "over": "15.2"}
            ],
        }
    ]
    innings, available = _normalize_scorecard_innings(raw)
    assert available is True
    assert len(innings) == 1
    inn = innings[0]
    assert inn["batting"][0]["batsman"]["id"] == "vk-1"
    assert inn["bowling"][0]["bowler"]["id"] == "ms-1"
    assert inn["extras"]["r"] == 12
    assert inn["totals"]["R"] == 185
    assert inn["fallOfWickets"][0]["batsman"]["id"] == "vk-1"


def test_scorecard_not_available_error_uses_cached_summary(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-p16-na")

    async def fake_fetch(url, params, **_kwargs):
        if url.endswith("/currentMatches"):
            return {
                "info": {"totalRows": 1},
                "data": [
                    {
                        "id": "sc-na-1",
                        "name": "Local XI vs City XI",
                        "matchType": "t20",
                        "status": "Live",
                        "matchStarted": True,
                        "matchEnded": False,
                        "teams": ["Local XI", "City XI"],
                    }
                ],
            }
        raise RuntimeError("External API error: Scorecard not available for this match")

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_fetch)
    client = TestClient(main_module.app)

    assert client.get("/api/cricket/matches?category=all").status_code == 200
    detail = client.get("/api/cricket/matches/sc-na-1")
    assert detail.status_code == 200
    body = detail.json()
    assert body["scorecard_available"] is False
    assert body["match"]["id"] == "sc-na-1"
    assert "not published" in body["message"].lower()


def test_player_profile_format_order_and_missing_fields(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-p16-pl")

    mock_fetch = AsyncMock(
        return_value={
            "data": {
                "id": "p-order",
                "name": "Jasprit Bumrah",
                "stats": [
                    {"fn": "bowling", "matchtype": "ipl", "stat": "wkts", "value": "165"},
                    {"fn": "bowling", "matchtype": "t20i", "stat": "wkts", "value": "89"},
                    {"fn": "bowling", "matchtype": "test", "stat": "wkts", "value": "205"},
                    {"fn": "bowling", "matchtype": "odi", "stat": "wkts", "value": "149"},
                ],
            }
        }
    )
    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", mock_fetch)
    client = TestClient(main_module.app)

    resp = client.get("/api/cricket/players/p-order")
    assert resp.status_code == 200
    body = resp.json()
    assert body["formats"] == ["test", "odi", "t20i", "ipl"]
    assert body["player"]["country"] is None
    assert body["player"]["role"] is None
    assert body["player"]["batting_style"] is None
    assert body["player"]["bowling_style"] is None
    assert body["player"]["image_url"] is None
    assert body["player"]["is_demo"] is False
    assert body["recent_available"] is False
    assert body["recent_performances"] == []


def test_whitespace_external_match_id_returns_404(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-p16-ws")

    mock_fetch = AsyncMock(side_effect=AssertionError("Should not call upstream for empty ID"))
    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", mock_fetch)

    client = TestClient(main_module.app)
    resp = client.get("/api/cricket/matches/%20%20")
    assert resp.status_code == 404
    assert mock_fetch.await_count == 0
