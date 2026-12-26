"""Phase 13 tests: real cricket provider layer, normalization, filters, cache, and news."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import config
from app.services.cricket_provider import (
    QuotaExceededError,
    _filter_matches,
    _normalize_cricapi_match,
    cricket_cache,
    reset_quota_state,
)


@pytest.fixture(autouse=True)
def _clear_cache(monkeypatch):
    settings = config.get_settings()
    monkeypatch.setattr(settings, "redis_enabled", False)
    cricket_cache._redis = None
    cricket_cache.clear()
    reset_quota_state()
    yield
    cricket_cache._redis = None
    cricket_cache.clear()
    reset_quota_state()


def test_unconfigured_providers_return_honest_empty_payload(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "")
    monkeypatch.setattr(settings, "news_api_key", "")

    client = TestClient(main_module.app)

    status_resp = client.get("/api/cricket/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["cricket_api_configured"] is False
    assert status_resp.json()["news_api_configured"] is False

    matches_resp = client.get("/api/cricket/matches?category=live")
    assert matches_resp.status_code == 200
    body = matches_resp.json()
    assert body["configured"] is False
    assert body["matches"] == []

    news_resp = client.get("/api/cricket/news")
    assert news_resp.status_code == 200
    nbody = news_resp.json()
    assert nbody["configured"] is False
    assert nbody["articles"] == []


def test_normalize_and_filter_matches() -> None:
    today = date.today().isoformat()
    intl_live = _normalize_cricapi_match(
        {
            "id": "m1",
            "name": "India vs Australia, 1st T20I",
            "matchType": "t20",
            "series_name": "Australia tour of India (T20I)",
            "status": "India need 24 runs in 12 balls",
            "matchStarted": True,
            "matchEnded": False,
            "date": today,
            "teams": ["India", "Australia"],
            "score": [{"inning": "India Inning 1", "r": 160, "w": 4, "o": 18.0}],
        }
    )
    dom_done = _normalize_cricapi_match(
        {
            "id": "m2",
            "name": "Mumbai Indians vs Chennai Super Kings",
            "matchType": "t20",
            "series_name": "IPL",
            "status": "Mumbai Indians won by 5 wickets",
            "matchStarted": True,
            "matchEnded": True,
            "date": "2026-04-10",
            "teams": ["Mumbai Indians", "Chennai Super Kings"],
        }
    )
    odi_up = _normalize_cricapi_match(
        {
            "id": "m3",
            "name": "England vs South Africa, 1st ODI",
            "matchType": "odi",
            "series_name": "ICC Champions Trophy",
            "status": "Match not started",
            "matchStarted": False,
            "matchEnded": False,
            "date": "2026-12-30",
            "teams": ["England", "South Africa"],
        }
    )

    assert intl_live["scope"] == "international"
    assert intl_live["status"] == "live"
    assert intl_live["is_demo"] is False
    assert dom_done["scope"] == "franchise"
    assert dom_done["status"] == "completed"
    assert odi_up["status"] == "upcoming"

    all_m = [intl_live, dom_done, odi_up]
    assert [m["id"] for m in _filter_matches(all_m, category="live")] == ["m1"]
    assert [m["id"] for m in _filter_matches(all_m, category="completed")] == ["m2"]
    assert [m["id"] for m in _filter_matches(all_m, category="upcoming")] == ["m3"]
    assert [m["id"] for m in _filter_matches(all_m, scope="franchise")] == ["m2"]
    assert [m["id"] for m in _filter_matches(all_m, match_format="odi")] == ["m3"]
    assert [m["id"] for m in _filter_matches(all_m, query="chennai")] == ["m2"]


def test_configured_provider_uses_ttl_cache(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-123")
    monkeypatch.setattr(settings, "cricket_cache_ttl_seconds", 60)

    mock_fetch = AsyncMock(
        side_effect=lambda url, _params, **_kw: {"data": []}
        if url.endswith(("/matches", "/series"))
        else {
            "data": [
                {
                    "id": "cached-1",
                    "name": "India vs England, 1st Test",
                    "matchType": "test",
                    "series_name": "Test Match Series",
                    "status": "Day 2: Stumps",
                    "matchStarted": True,
                    "matchEnded": False,
                    "teams": ["India", "England"],
                }
            ]
        }
    )
    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", mock_fetch)

    client = TestClient(main_module.app)
    r1 = client.get("/api/cricket/matches?category=all")
    r2 = client.get("/api/cricket/matches?category=live")

    assert r1.status_code == 200 and r1.json()["cached"] is False
    assert r2.status_code == 200 and r2.json()["cached"] is True
    # 1 call for /currentMatches + 1 call for /matches + 1 call for /series (all cached in Redis)
    assert mock_fetch.await_count == 3


def test_category_endpoints_counts_and_date_gmt_fallback(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-456")
    today = date.today().isoformat()

    mock_fetch = AsyncMock(
        return_value={
            "data": [
                {
                    "id": "live-1",
                    "name": "India vs New Zealand, 1st Test",
                    "matchType": "test",
                    "series_name": "New Zealand tour of India",
                    "status": "Day 1: Tea",
                    "matchStarted": True,
                    "matchEnded": False,
                    "date": today,
                    "teams": ["India", "New Zealand"],
                },
                {
                    "id": "today-up-1",
                    "name": "Sydney Sixers vs Melbourne Stars",
                    "matchType": "t20",
                    "series_name": "BBL",
                    "status": "Match not started",
                    "matchStarted": False,
                    "matchEnded": False,
                    "date": "",
                    "dateTimeGMT": f"{today}T18:00:00Z",
                    "teams": ["Sydney Sixers", "Melbourne Stars"],
                },
                {
                    "id": "up-1",
                    "name": "Australia vs England, 2nd ODI",
                    "matchType": "odi",
                    "series_name": "England tour of Australia",
                    "status": "Match not started",
                    "matchStarted": False,
                    "matchEnded": False,
                    "date": "2027-01-15",
                    "teams": ["Australia", "England"],
                },
                {
                    "id": "done-1",
                    "name": "Kolkata Knight Riders vs RCB",
                    "matchType": "t20",
                    "series_name": "IPL",
                    "status": "KKR won by 4 wickets",
                    "matchStarted": True,
                    "matchEnded": True,
                    "date": "2026-05-01",
                    "teams": ["KKR", "RCB"],
                },
            ]
        }
    )
    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", mock_fetch)

    client = TestClient(main_module.app)

    all_resp = client.get("/api/cricket/matches?category=all")
    assert all_resp.status_code == 200
    body = all_resp.json()
    assert body["counts"] == {
        "all": 4,
        "live": 1,
        "today": 2,
        "upcoming": 2,
        "completed": 1,
    }
    assert all(m["is_demo"] is False for m in body["matches"])

    assert [m["id"] for m in client.get("/api/cricket/matches/live").json()["matches"]] == ["live-1"]
    assert {m["id"] for m in client.get("/api/cricket/matches/today").json()["matches"]} == {"live-1", "today-up-1"}
    assert {m["id"] for m in client.get("/api/cricket/matches/upcoming").json()["matches"]} == {"today-up-1", "up-1"}
    assert [m["id"] for m in client.get("/api/cricket/matches/completed").json()["matches"]] == ["done-1"]

    # Exact matchType classification
    by_id = {m["id"]: m for m in body["matches"]}
    assert by_id["live-1"]["scope"] == "international"
    assert by_id["up-1"]["scope"] == "international"
    assert by_id["today-up-1"]["scope"] == "franchise"
    assert by_id["done-1"]["scope"] == "franchise"

    # Competitions route
    comps_resp = client.get("/api/cricket/competitions")
    assert comps_resp.status_code == 200
    comp_names = {c["name"] for c in comps_resp.json()["competitions"]}
    assert "BBL" in comp_names and "IPL" in comp_names


def test_match_detail_scorecard_and_404(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-789")

    async def fake_fetch(url, params, **_kwargs):
        if params.get("id") == "missing":
            return {"data": None}
        return {
            "data": {
                "id": "sc-1",
                "name": "India vs South Africa, 1st T20I",
                "matchType": "t20",
                "series_name": "South Africa tour of India (T20I)",
                "status": "India won by 20 runs",
                "matchStarted": True,
                "matchEnded": True,
                "teams": ["India", "South Africa"],
                "scorecard": [{"inning": "India Inning 1", "batting": [], "bowling": []}],
            }
        }

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_fetch)
    client = TestClient(main_module.app)

    r_ok = client.get("/api/cricket/matches/sc-1")
    assert r_ok.status_code == 200
    assert r_ok.json()["match"]["id"] == "sc-1"
    assert len(r_ok.json()["scorecard"]) == 1

    r_alias = client.get("/api/cricket/matches/sc-1/scorecard")
    assert r_alias.status_code == 200
    assert r_alias.json()["cached"] is True

    r_missing = client.get("/api/cricket/matches/missing")
    assert r_missing.status_code == 404


def test_news_configured_cache_and_provider_error_502(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "news_api_key", "news-key-123")
    monkeypatch.setattr(settings, "cricket_api_key", "cricket-key-123")

    mock_news = AsyncMock(
        return_value={
            "articles": [
                {
                    "title": "Test Match Preview",
                    "description": "Preview of the upcoming Test series.",
                    "source": {"name": "Cricket Wire"},
                    "url": "https://example.com/test-preview",
                    "urlToImage": None,
                    "publishedAt": "2026-12-23T00:00:00Z",
                }
            ]
        }
    )
    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", mock_news)

    client = TestClient(main_module.app)
    r1 = client.get("/api/cricket/news?q=test")
    r2 = client.get("/api/cricket/news?q=test")
    assert r1.status_code == 200 and r1.json()["cached"] is False
    assert r2.status_code == 200 and r2.json()["cached"] is True
    assert r1.json()["total"] == 1
    assert mock_news.await_count == 1

    # Upstream failure -> 502 on matches & competitions
    async def fail_fetch(*_args, **_kwargs):
        raise RuntimeError("External API error: Quota exceeded")

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fail_fetch)
    assert client.get("/api/cricket/matches").status_code == 502
    assert client.get("/api/cricket/competitions").status_code == 502


def test_provider_failure_payload_raises_runtime_error() -> None:
    import asyncio
    from unittest.mock import MagicMock, patch

    from app.services.cricket_provider import _get_json_with_retry

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {"status": "failure", "reason": "Invalid apikey"}

    mock_client = AsyncMock()
    mock_client.get.return_value = mock_resp
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None

    with patch("app.services.cricket_provider.httpx.AsyncClient", return_value=mock_client):
        with pytest.raises(RuntimeError, match="Invalid apikey"):
            asyncio.run(_get_json_with_retry("https://api.cricapi.com/v1/currentMatches", {"apikey": "bad"}))


def test_pagination_deduplication_and_status_edge_cases(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-pages")
    today = date.today().isoformat()

    calls = []

    async def fake_paged_fetch(url, params, **_kwargs):
        if url.endswith(("/matches", "/series")):
            return {"info": {"totalRows": 0}, "data": []}
        offset = params.get("offset", 0)
        calls.append(offset)
        if offset == 0:
            return {
                "info": {"totalRows": 27},
                "data": [
                    {
                        "id": f"done-{i}",
                        "name": f"Team A vs Team B, {i}th Match, Demo Cup, 2026",
                        "matchType": "t20",
                        "status": "Team A won by 5 runs",
                        "matchStarted": True,
                        "matchEnded": True,
                        "date": "2026-12-20",
                        "teams": ["Team A", "Team B"],
                    }
                    for i in range(25)
                ],
            }
        # offset == 25 includes a duplicate id, one live match, and one upcoming match wrongly marked started
        return {
            "info": {"totalRows": 27},
            "data": [
                {
                    "id": "done-0",  # duplicate across pages
                    "name": "Team A vs Team B, 0th Match, Demo Cup, 2026",
                    "matchType": "t20",
                    "status": "Team A won by 5 runs",
                    "matchStarted": True,
                    "matchEnded": True,
                    "date": "2026-12-20",
                    "teams": ["Team A", "Team B"],
                },
                {
                    "id": "live-page-2",
                    "name": "MP Malwa Royals vs South Zone PDC, 113th Match, Indian Softball Cricket League 2026",
                    "matchType": "t20",
                    "status": "MP Malwa Royals opt to bat",
                    "matchStarted": True,
                    "matchEnded": False,
                    "date": today,
                    "teams": ["MP Malwa Royals", "South Zone PDC"],
                },
                {
                    "id": "up-edge",
                    "name": "India vs Australia, 1st T20I, Border Series, 2026",
                    "matchType": "t20",
                    "status": "Match starts at Dec 25, 08:00 GMT",
                    "matchStarted": True,
                    "matchEnded": False,
                    "date": "2027-12-25",
                    "teams": ["India", "Australia"],
                },
            ],
        }

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_paged_fetch)
    client = TestClient(main_module.app)

    resp = client.get("/api/cricket/matches?category=all")
    assert resp.status_code == 200
    body = resp.json()
    assert calls == [0, 25]
    assert body["counts"] == {
        "all": 27,
        "live": 1,
        "today": 1,
        "upcoming": 1,
        "completed": 25,
    }
    by_id = {m["id"]: m for m in body["matches"]}
    assert by_id["live-page-2"]["status"] == "live"
    assert by_id["live-page-2"]["scope"] == "domestic"
    assert by_id["live-page-2"]["series"] == "Indian Softball Cricket League 2026"
    assert by_id["up-edge"]["status"] == "upcoming"
    assert by_id["up-edge"]["scope"] == "international"
    assert by_id["up-edge"]["series"] == "Border Series, 2026"

    # Second call uses cache and makes no additional upstream requests
    assert client.get("/api/cricket/matches/live").json()["cached"] is True
    assert calls == [0, 25]


def test_unavailable_scorecard_falls_back_to_cached_match_and_caches(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-fallback")

    scorecard_calls = 0

    async def fake_fetch(url, params, **_kwargs):
        nonlocal scorecard_calls
        if url.endswith("/currentMatches"):
            return {
                "info": {"totalRows": 1},
                "data": [
                    {
                        "id": "real-no-sc",
                        "name": "South Zone PDC vs MP Malwa Royals, Indian Softball Cricket League 2026",
                        "matchType": "t20",
                        "status": "MP Malwa Royals opt to bat",
                        "matchStarted": True,
                        "matchEnded": False,
                        "teams": ["South Zone PDC", "MP Malwa Royals"],
                        "score": [{"inning": "mp malwa royals Inning 1", "r": 42, "w": 4, "o": 5.4}],
                    }
                ],
            }
        if url.endswith(("/matches", "/series")):
            return {"info": {"totalRows": 0}, "data": []}
        scorecard_calls += 1
        raise RuntimeError(f"External API error: ERR: Scorecard {params.get('id')} not found")

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_fetch)
    client = TestClient(main_module.app)

    # Populate match listing cache first
    assert client.get("/api/cricket/matches?category=all").status_code == 200

    # First detail call: returns 200 with real match summary & scorecard_available=False
    r1 = client.get("/api/cricket/matches/real-no-sc")
    assert r1.status_code == 200
    j1 = r1.json()
    assert j1["scorecard_available"] is False
    assert j1["scorecard"] == []
    assert j1["match"]["id"] == "real-no-sc"
    assert j1["match"]["scores"][0]["runs"] == 42
    assert j1["cached"] is False
    assert scorecard_calls == 1

    # Second detail call: served from cache (saves 10 quota hits!)
    r2 = client.get("/api/cricket/matches/real-no-sc/scorecard")
    assert r2.status_code == 200
    assert r2.json()["cached"] is True
    assert scorecard_calls == 1

    # Unknown match ID not in cached listing -> 404
    r_unknown = client.get("/api/cricket/matches/does-not-exist")
    assert r_unknown.status_code == 404


def test_player_search_profile_stats_recent_and_squad(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-players")

    calls = []

    async def fake_fetch(url, params, **_kwargs):
        calls.append((url.rsplit("/", 1)[-1], params.get("id") or params.get("search")))
        if url.endswith("/players"):
            return {
                "data": [
                    {"id": "p-1", "name": "Virat Kohli", "country": "India"},
                    {"id": "p-1", "name": "Virat Kohli", "country": "India"},  # duplicate
                    {"id": "p-2", "name": "Virat Singh", "country": "India"},
                ]
            }
        if url.endswith("/players_info"):
            if params.get("id") == "missing-player":
                raise RuntimeError("External API error: Player not found")
            return {
                "data": {
                    "id": "p-1",
                    "name": "Virat Kohli",
                    "country": "India",
                    "role": "Batsman",
                    "battingStyle": "Right Handed Bat",
                    "bowlingStyle": "Right-arm medium",
                    "dateOfBirth": "1988-11-05T00:00:00",
                    "placeOfBirth": "Delhi",
                    "playerImg": "https://example.com/vk.jpg",
                    "stats": [
                        {"fn": "batting", "matchtype": "odi", "stat": "runs", "value": "13906"},
                        {"fn": "batting", "matchtype": "t20i", "stat": "m", "value": "125"},
                        {"fn": "bowling", "matchtype": "odi", "stat": "wkts", "value": "5"},
                    ],
                }
            }
        if url.endswith("/match_squad"):
            return {
                "data": [
                    {
                        "teamName": "India",
                        "shortname": "IND",
                        "players": [
                            {"id": "p-1", "name": "Virat Kohli", "role": "Batsman"},
                            {"id": "p-1", "name": "Virat Kohli", "role": "Batsman"},
                        ],
                    }
                ]
            }
        raise AssertionError(f"Unexpected url: {url}")

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", fake_fetch)
    client = TestClient(main_module.app)

    # Search deduplicates & caches
    s1 = client.get("/api/cricket/players/search?q=Virat")
    assert s1.status_code == 200 and s1.json()["total"] == 2 and s1.json()["cached"] is False
    s2 = client.get("/api/cricket/players/search?q=Virat")
    assert s2.status_code == 200 and s2.json()["cached"] is True

    # Profile + grouped stats + caching
    p1 = client.get("/api/cricket/players/p-1")
    assert p1.status_code == 200
    pj = p1.json()
    assert pj["player"]["id"] == "p-1"
    assert pj["player"]["is_demo"] is False
    assert pj["stats"]["odi"]["batting"]["runs"] == "13906"
    assert pj["stats"]["odi"]["bowling"]["wkts"] == "5"
    assert pj["recent_available"] is False

    # Dedicated stats route uses cache
    st = client.get("/api/cricket/players/p-1/stats")
    assert st.status_code == 200 and st.json()["cached"] is True

    # Recent performances route is honest
    rec = client.get("/api/cricket/players/p-1/recent")
    assert rec.status_code == 200 and rec.json()["available"] is False and rec.json()["performances"] == []

    # Missing player -> 404
    assert client.get("/api/cricket/players/missing-player").status_code == 404

    # Squad route deduplicates & caches
    sq1 = client.get("/api/cricket/matches/m-squad/squad")
    assert sq1.status_code == 200 and sq1.json()["available"] is True
    assert len(sq1.json()["squads"][0]["players"]) == 1
    assert client.get("/api/cricket/matches/m-squad/squad").json()["cached"] is True


def test_quota_exceeded_circuit_breaker_and_stale_fallback(monkeypatch) -> None:
    settings = config.get_settings()
    monkeypatch.setattr(settings, "cricket_api_key", "test-key-quota")

    # Seed an already-expired stale player profile in cache
    cricket_cache.set(
        "cricapi:player_info:vk-stale",
        {
            "configured": True,
            "provider": "cricapi",
            "player": {"id": "vk-stale", "name": "Virat Kohli", "is_demo": False},
            "stats": {"odi": {"batting": {"runs": "14181"}, "bowling": {}}},
            "formats": ["odi"],
            "recent_performances": [],
            "recent_available": False,
            "cached": False,
        },
        ttl_seconds=1,
    )
    # Force expiry without sleeping
    cricket_cache._store["cricapi:player_info:vk-stale"].expires_at = 0.0

    upstream_calls = 0

    async def quota_fail(*_args, **_kwargs):
        nonlocal upstream_calls
        upstream_calls += 1
        raise QuotaExceededError("Daily CricketData.org API quota reached (100 hits/day).")

    monkeypatch.setattr("app.services.cricket_provider._get_json_with_retry", quota_fail)
    client = TestClient(main_module.app)

    # First call for stale player returns 200 with stale cached data
    r_stale = client.get("/api/cricket/players/vk-stale")
    assert r_stale.status_code == 200
    assert r_stale.json()["stale"] is True
    assert r_stale.json()["quota_exceeded"] is True
    assert r_stale.json()["player"]["name"] == "Virat Kohli"
    assert upstream_calls == 1

    # Now trip the circuit breaker via a fresh uncached player
    from app.services.cricket_provider import _mark_quota_exceeded

    _mark_quota_exceeded("hits today exceeded hits limit")
    r_429 = client.get("/api/cricket/players/uncached-player")
    assert r_429.status_code == 429
    assert "quota" in r_429.json()["detail"].lower()
    # Circuit breaker stopped the upstream call completely!
    assert upstream_calls == 1

    # Status endpoint reflects quota exceeded state
    st = client.get("/api/cricket/status").json()
    assert st["quota"]["quota_exceeded"] is True


def test_concurrent_requests_coalesce_to_single_upstream_call() -> None:
    import asyncio
    from unittest.mock import patch

    from app.services.cricket_provider import fetch_external_player_info

    settings = config.get_settings()
    orig_key = settings.cricket_api_key
    settings.cricket_api_key = "test-key-coalesce"
    calls = 0

    async def slow_fetch(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return {
            "data": {
                "id": "p-coalesce",
                "name": "Pat Cummins",
                "stats": [],
            }
        }

    try:
        async def run():
            with patch("app.services.cricket_provider._get_json_with_retry", slow_fetch):
                return await asyncio.gather(
                    *[fetch_external_player_info("p-coalesce") for _ in range(5)]
                )

        results = asyncio.run(run())
        assert calls == 1
        assert all(r["player"]["name"] == "Pat Cummins" for r in results)
    finally:
        settings.cricket_api_key = orig_key


def test_redis_cache_persistence_and_fallback(monkeypatch) -> None:
    from app.services.cricket_provider import (
        REDIS_KEY_PREFIX,
        REDIS_QUOTA_KEY,
        REDIS_STALE_PREFIX,
        TTLCache,
        _mark_quota_exceeded,
        _quota_state,
        get_quota_status,
    )

    class _FakePipe:
        def __init__(self, store):
            self._store = store
            self._ops = []

        def set(self, k, v, ex=None):
            self._ops.append((k, v, ex))
            return self

        def execute(self):
            for k, v, ex in self._ops:
                self._store[k] = (v, ex)

    class _FakeRedis:
        def __init__(self):
            self.data = {}
            self.fail = False

        def _guard(self):
            if self.fail:
                raise ConnectionError("Redis unreachable")

        def get(self, k):
            self._guard()
            item = self.data.get(k)
            return item[0] if item else None

        def set(self, k, v, ex=None):
            self._guard()
            self.data[k] = (v, ex)

        def delete(self, *keys):
            self._guard()
            for k in keys:
                self.data.pop(k, None)

        def pipeline(self):
            self._guard()
            return _FakePipe(self.data)

        def scan_iter(self, match="*"):
            self._guard()
            prefix = match.rstrip("*")
            return [k for k in list(self.data.keys()) if k.startswith(prefix)]

    fake = _FakeRedis()
    settings = config.get_settings()
    monkeypatch.setattr(settings, "redis_enabled", True)
    cache = TTLCache()
    cache._redis = fake

    assert cache.backend_name == "redis"
    cache.set("demo:key", {"runs": 100}, ttl_seconds=300)
    assert REDIS_KEY_PREFIX + "demo:key" in fake.data
    assert REDIS_STALE_PREFIX + "demo:key" in fake.data
    assert cache.get("demo:key") == {"runs": 100}

    # Simulate fresh key expiry in Redis; stale copy still available
    fake.data.pop(REDIS_KEY_PREFIX + "demo:key")
    assert cache.get("demo:key") is None
    assert cache.get_stale("demo:key") == {"runs": 100}

    # Simulate quota breaker persisting in Redis across backend restart
    cricket_cache._redis = fake
    _mark_quota_exceeded("hits today exceeded hits limit")
    assert REDIS_QUOTA_KEY in fake.data
    # Clear process-local state to simulate container restart
    _quota_state["exceeded"] = False
    _quota_state["cooldown_until"] = 0.0
    _quota_state["reason"] = ""
    _quota_state["detected_at"] = None
    assert get_quota_status()["quota_exceeded"] is True

    # Simulate Redis failure -> seamless in-memory fallback without crashing
    fake.fail = True
    cache.set("fallback:key", {"ok": True}, ttl_seconds=60)
    assert cache.get("fallback:key") == {"ok": True}
    assert cache.backend_name == "memory"
