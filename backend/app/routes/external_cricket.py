"""External real cricket matches, scorecards, and authorized news routes (Phase 13)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, status

from app.services.cricket_provider import (
    ProviderCooldownError,
    QuotaExceededError,
    fetch_cricket_news,
    fetch_external_match_detail,
    fetch_external_match_squad,
    fetch_external_matches,
    fetch_external_player_info,
    get_provider_status,
    search_external_players,
)


def _raise_upstream_error(exc: RuntimeError) -> None:
    if isinstance(exc, QuotaExceededError):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc
    if isinstance(exc, ProviderCooldownError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=str(exc),
    ) from exc

router = APIRouter(prefix="/api/cricket", tags=["Real Cricket Data & News"])


@router.get("/status")
def cricket_provider_status() -> dict:
    """Report whether external cricket and news API providers are configured."""
    return get_provider_status()


@router.get("/matches")
async def list_external_matches(
    category: Literal["all", "live", "today", "upcoming", "completed"] = Query(default="all"),
    scope: Literal["all", "international", "domestic", "franchise", "unknown"] = Query(default="all"),
    format: Literal["all", "test", "odi", "t20"] = Query(default="all"),
    q: str = Query(default="", max_length=100),
) -> dict:
    """Fetch normalized real cricket matches with category, scope, format, and search filters."""
    try:
        return await fetch_external_matches(
            category=category,
            scope=scope,
            match_format=format,
            query=q,
        )
    except RuntimeError as exc:
        _raise_upstream_error(exc)


@router.get("/matches/live")
async def list_live_external_matches(
    scope: Literal["all", "international", "domestic", "franchise", "unknown"] = Query(default="all"),
    format: Literal["all", "test", "odi", "t20"] = Query(default="all"),
    q: str = Query(default="", max_length=100),
) -> dict:
    return await list_external_matches(category="live", scope=scope, format=format, q=q)


@router.get("/matches/today")
async def list_today_external_matches(
    scope: Literal["all", "international", "domestic", "franchise", "unknown"] = Query(default="all"),
    format: Literal["all", "test", "odi", "t20"] = Query(default="all"),
    q: str = Query(default="", max_length=100),
) -> dict:
    return await list_external_matches(category="today", scope=scope, format=format, q=q)


@router.get("/matches/upcoming")
async def list_upcoming_external_matches(
    scope: Literal["all", "international", "domestic", "franchise", "unknown"] = Query(default="all"),
    format: Literal["all", "test", "odi", "t20"] = Query(default="all"),
    q: str = Query(default="", max_length=100),
) -> dict:
    return await list_external_matches(category="upcoming", scope=scope, format=format, q=q)


@router.get("/matches/completed")
async def list_completed_external_matches(
    scope: Literal["all", "international", "domestic", "franchise", "unknown"] = Query(default="all"),
    format: Literal["all", "test", "odi", "t20"] = Query(default="all"),
    q: str = Query(default="", max_length=100),
) -> dict:
    return await list_external_matches(category="completed", scope=scope, format=format, q=q)


@router.get("/competitions")
async def list_competitions() -> dict:
    """Return unique real competitions/series from the provider feed."""
    try:
        res = await fetch_external_matches(category="all")
    except RuntimeError as exc:
        _raise_upstream_error(exc)
    if not res.get("configured"):
        return {
            "configured": False,
            "provider": res.get("provider"),
            "competitions": [],
            "message": res.get("message"),
        }
    seen: dict[str, dict] = {}
    for m in res.get("matches", []):
        series = m.get("series")
        if series and series not in seen:
            seen[series] = {"name": series, "scope": m.get("scope"), "format": m.get("format")}
    return {
        "configured": True,
        "provider": res.get("provider"),
        "competitions": list(seen.values()),
    }


@router.get("/matches/{external_id}")
async def get_external_match(external_id: str) -> dict:
    """Fetch normalized match detail and scorecard from the configured provider."""
    try:
        result = await fetch_external_match_detail(external_id)
    except RuntimeError as exc:
        _raise_upstream_error(exc)
    if result.get("configured") and result.get("match") is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=result.get("message") or f"Match '{external_id}' not found.",
        )
    return result


@router.get("/matches/{external_id}/scorecard")
async def get_external_match_scorecard(external_id: str) -> dict:
    """Dedicated scorecard alias for Phase D API contract."""
    return await get_external_match(external_id)


@router.get("/matches/{external_id}/squad")
async def get_external_match_squad(external_id: str) -> dict:
    """Fetch match playing XI / squad on demand (cached to protect provider quota)."""
    try:
        return await fetch_external_match_squad(external_id)
    except RuntimeError as exc:
        _raise_upstream_error(exc)


@router.get("/players/search")
async def search_players(
    q: str = Query(default="", max_length=80),
) -> dict:
    """Search real cricket players by name using the configured provider."""
    try:
        return await search_external_players(query=q)
    except RuntimeError as exc:
        _raise_upstream_error(exc)


@router.get("/players/{player_id}")
async def get_external_player(player_id: str) -> dict:
    """Fetch real player profile and format-wise career statistics."""
    try:
        result = await fetch_external_player_info(player_id)
    except RuntimeError as exc:
        _raise_upstream_error(exc)
    if result.get("configured") and result.get("player") is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=result.get("message") or f"Player '{player_id}' not found.",
        )
    return result


@router.get("/players/{player_id}/stats")
async def get_external_player_stats(player_id: str) -> dict:
    """Return format-wise batting and bowling statistics for a real player."""
    result = await get_external_player(player_id)
    return {
        "configured": result.get("configured"),
        "provider": result.get("provider"),
        "player_id": player_id,
        "formats": result.get("formats", []),
        "stats": result.get("stats", {}),
        "cached": result.get("cached", False),
    }


@router.get("/players/{player_id}/recent")
async def get_external_player_recent(player_id: str) -> dict:
    """Honest recent-performances route (not provided by CricAPI players_info)."""
    return {
        "configured": get_provider_status()["cricket_api_configured"],
        "provider": get_provider_status()["provider"],
        "player_id": player_id,
        "available": False,
        "performances": [],
        "message": (
            "Recent match-by-match performances are not provided by the CricketData.org "
            "players_info endpoint."
        ),
    }


@router.get("/news")
async def get_cricket_news(
    q: str = Query(default="cricket", max_length=80),
    page_size: int = Query(default=12, ge=1, le=30),
) -> dict:
    """Fetch authorized cricket news articles."""
    try:
        return await fetch_cricket_news(query=q, page_size=page_size)
    except RuntimeError as exc:
        _raise_upstream_error(exc)
