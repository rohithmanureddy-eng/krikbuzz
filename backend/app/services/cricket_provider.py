"""Provider-independent real cricket data & news integration service (Phase 13).

Never fabricates real-world matches, scores, fixtures, or news headlines.
When API keys are not configured, returns an explicit unconfigured status.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx
import redis

from app.config import get_settings

logger = logging.getLogger("krikbuzz.cricket_provider")

IST = ZoneInfo("Asia/Kolkata")

# Checked in order: FRANCHISE -> DOMESTIC -> INTERNATIONAL -> UNKNOWN.
# Format (ODI/T20/Test) is NEVER used alone to infer scope.
FRANCHISE_PATTERNS = (
    r"\bindian premier league\b",
    r"\bipl\b",
    r"\bwomen'?s premier league\b",
    r"\bwomens premier league\b",
    r"\bwpl\b",
    r"\bbig bash league\b",
    r"\bwomen'?s big bash\b",
    r"\bbbl\b",
    r"\bwbbl\b",
    r"\bpakistan super league\b",
    r"\bpsl\b",
    r"\bcaribbean premier league\b",
    r"\bcpl\b",
    r"\bsa20\b",
    r"\binternational league t20\b",
    r"\bilt20\b",
    r"\bthe hundred\b",
    r"\bmajor league cricket\b",
    r"\bmlc\b",
    r"\blanka premier league\b",
    r"\blpl\b",
    r"\bbangladesh premier league\b",
    r"\bbpl\b",
    r"\bsuper smash\b",
    r"\bt10 league\b",
    r"\bglobal t20\b",
    r"\bnepal premier league\b",
    r"\bfranchise\b",
)

DOMESTIC_PATTERNS = (
    r"\bvijay hazare\b",
    r"\branji trophy\b",
    r"\bsyeds?\s+mushtaq ali\b",
    r"\bduleep trophy\b",
    r"\bdeodhar trophy\b",
    r"\birani cup\b",
    r"\bck nayudu\b",
    r"\bcooch behar\b",
    r"\bindian softball cricket league\b",
    r"\bsheffield shield\b",
    r"\bmarsh cup\b",
    r"\bone[- ]day cup\b",
    r"\bcounty championship\b",
    r"\bt20 blast\b",
    r"\bvitality blast\b",
    r"\bplunket shield\b",
    r"\bford trophy\b",
    r"\bpro50\b",
    r"\blogan cup\b",
    r"\bcsa t20\b",
    r"\bcsa four[- ]day\b",
    r"\bcsa provincial\b",
    r"\bsenior women'?s (?:one day|t20)\b",
    r"\bstate (?:cup|trophy|league)\b",
    r"\bdomestic\b",
)

INTERNATIONAL_PATTERNS = (
    r"\btour of\b",
    r"\bicc\b",
    r"\bworld cup\b",
    r"\bworld test championship\b",
    r"\bchampions trophy\b",
    r"\basia cup\b",
    r"\bt20i\b",
    r"\btest match\b",
    r"\bashes\b",
    r"\bborder[- ]gavaskar\b",
    r"\bbilateral\b",
    r"\btri[- ]series\b",
    r"\bquadrangular\b",
    r"\bnations?\s+cup\b",
    r"\binternational\b",
)

_FRANCHISE_RE = re.compile("|".join(FRANCHISE_PATTERNS), re.IGNORECASE)
_DOMESTIC_RE = re.compile("|".join(DOMESTIC_PATTERNS), re.IGNORECASE)
_INTERNATIONAL_RE = re.compile("|".join(INTERNATIONAL_PATTERNS), re.IGNORECASE)


@dataclass
class _CacheEntry:
    expires_at: float
    payload: Any


class QuotaExceededError(RuntimeError):
    """Raised when the external provider reports daily/rate quota exhaustion."""


class ProviderCooldownError(RuntimeError):
    """Raised when the external provider temporarily blocks requests (e.g. 15-minute cooldown)."""


QUOTA_COOLDOWN_SECONDS = 900  # 15 minutes default for temporary provider blocks
SCORECARD_ESTIMATED_HITS = 10
SQUAD_ESTIMATED_HITS = 10
MATCH_LIST_MIN_TTL_SECONDS = 300
UPCOMING_MATCHES_CACHE_TTL_SECONDS = 21600  # 6 hours to protect daily free-tier quota
COMPLETED_SCORECARD_TTL_SECONDS = 86400  # 24 hours
PLAYER_SEARCH_CACHE_TTL_SECONDS = 3600   # 1 hour
PLAYER_INFO_CACHE_TTL_SECONDS = 86400    # 24 hours
MATCH_SQUAD_CACHE_TTL_SECONDS = 3600     # 1 hour
STALE_RETENTION_SECONDS = 7 * 86400      # 7 days stale fallback retention
REDIS_KEY_PREFIX = "krikbuzz:cricket:cache:"
REDIS_STALE_PREFIX = "krikbuzz:cricket:stale:"
REDIS_QUOTA_KEY = "krikbuzz:cricket:quota_breaker"
REDIS_QUOTA_USAGE_KEY = "krikbuzz:cricket:quota_usage"
REDIS_COOLDOWN_KEY = "krikbuzz:cricket:provider_cooldown"


_last_redis_error: str | None = None


def _create_redis_client() -> redis.Redis | None:
    """Create a resilient Redis client when REDIS_ENABLED is true."""
    global _last_redis_error
    settings = get_settings()
    if not settings.redis_enabled:
        _last_redis_error = "redis_disabled"
        return None
    if not (settings.redis_url or "").strip():
        _last_redis_error = "empty_redis_url"
        return None
    try:
        client = redis.Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=3.0,
            socket_timeout=3.0,
        )
        client.ping()
        _last_redis_error = None
        return client
    except Exception as exc:
        _last_redis_error = type(exc).__name__
        logger.warning("Redis unavailable for cricket cache (%s); using in-memory fallback.", type(exc).__name__)
        return None


class TTLCache:
    """Hybrid Redis + in-memory TTL cache with stale-fallback support.

    Uses Redis when reachable so cache entries and quota state survive backend
    container restarts, and falls back seamlessly to process memory if Redis is down.
    """

    def __init__(self) -> None:
        self._store: dict[str, _CacheEntry] = {}
        self._redis: redis.Redis | None = None
        self._redis_retry_at: float = 0.0

    def _get_redis(self) -> redis.Redis | None:
        global _last_redis_error
        settings = get_settings()
        if not settings.redis_enabled:
            _last_redis_error = "redis_disabled"
            return None
        if self._redis is not None:
            return self._redis
        if time.monotonic() < self._redis_retry_at:
            return None
        client = _create_redis_client()
        if client is not None:
            self._redis = client
            return client
        self._redis_retry_at = time.monotonic() + 30.0
        return None

    def _drop_redis(self, exc: Exception) -> None:
        global _last_redis_error
        _last_redis_error = type(exc).__name__
        logger.warning("Redis cache operation failed (%s); falling back to memory.", type(exc).__name__)
        self._redis = None
        self._redis_retry_at = time.monotonic() + 30.0

    @property
    def backend_name(self) -> str:
        return "redis" if self._get_redis() is not None else "memory"

    def get(self, key: str) -> Any | None:
        r = self._get_redis()
        if r is not None:
            try:
                raw = r.get(REDIS_KEY_PREFIX + key)
                if raw is not None:
                    return json.loads(raw)
                return None
            except Exception as exc:
                self._drop_redis(exc)

        entry = self._store.get(key)
        if entry is None:
            return None
        if time.monotonic() >= entry.expires_at:
            return None
        return entry.payload

    def get_stale(self, key: str) -> Any | None:
        r = self._get_redis()
        if r is not None:
            try:
                raw = r.get(REDIS_STALE_PREFIX + key) or r.get(REDIS_KEY_PREFIX + key)
                if raw is not None:
                    return json.loads(raw)
            except Exception as exc:
                self._drop_redis(exc)

        entry = self._store.get(key)
        return entry.payload if entry is not None else None

    def set(self, key: str, payload: Any, ttl_seconds: int) -> None:
        safe_ttl = max(1, int(ttl_seconds))
        self._store[key] = _CacheEntry(
            expires_at=time.monotonic() + safe_ttl,
            payload=payload,
        )
        r = self._get_redis()
        if r is not None:
            try:
                serialized = json.dumps(payload)
                stale_ttl = max(safe_ttl * 4, STALE_RETENTION_SECONDS)
                pipe = r.pipeline()
                pipe.set(REDIS_KEY_PREFIX + key, serialized, ex=safe_ttl)
                pipe.set(REDIS_STALE_PREFIX + key, serialized, ex=stale_ttl)
                pipe.execute()
            except Exception as exc:
                self._drop_redis(exc)

    def clear(self) -> None:
        self._store.clear()
        r = self._get_redis()
        if r is not None:
            try:
                for prefix in (REDIS_KEY_PREFIX, REDIS_STALE_PREFIX):
                    keys = list(r.scan_iter(match=f"{prefix}*"))
                    if keys:
                        r.delete(*keys)
            except Exception as exc:
                self._drop_redis(exc)


cricket_cache = TTLCache()
_inflight_tasks: dict[str, asyncio.Task[Any]] = {}
_quota_state: dict[str, Any] = {
    "exceeded": False,
    "cooldown_until": 0.0,
    "reason": "",
    "detected_at": None,
}
_quota_usage: dict[str, Any] = {
    "hits_today": None,
    "hits_limit": None,
    "date_utc": None,
    "updated_at": None,
}
_provider_cooldown: dict[str, Any] = {
    "active": False,
    "until_epoch": 0.0,
    "reason": "",
    "detected_at": None,
}


def _seconds_until_next_utc_day(now_utc: datetime | None = None) -> int:
    """Return seconds remaining until 00:00 UTC next day (when CricAPI resets daily hits)."""
    ref = now_utc or datetime.now(timezone.utc)
    next_day = (ref + timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0)
    return max(60, int((next_day - ref).total_seconds()))


def _clear_quota_breaker() -> None:
    """Clear only the breaker flag without wiping recorded same-day usage."""
    _quota_state["exceeded"] = False
    _quota_state["cooldown_until"] = 0.0
    _quota_state["reason"] = ""
    _quota_state["detected_at"] = None
    r = cricket_cache._get_redis()
    if r is not None:
        try:
            r.delete(REDIS_QUOTA_KEY)
        except Exception as exc:
            cricket_cache._drop_redis(exc)


def record_quota_usage_from_payload(payload: Any) -> None:
    """Persist hitsToday/hitsLimit from CricAPI response info into memory & Redis."""
    if not isinstance(payload, dict):
        return
    info = payload.get("info")
    if not isinstance(info, dict):
        return
    hits_today = info.get("hitsToday")
    hits_limit = info.get("hitsLimit")
    if not isinstance(hits_today, int) and not isinstance(hits_limit, int):
        return
    today_utc = datetime.now(timezone.utc).date().isoformat()
    updated_at = datetime.now(timezone.utc).isoformat()
    if isinstance(hits_today, int):
        _quota_usage["hits_today"] = hits_today
    if isinstance(hits_limit, int):
        _quota_usage["hits_limit"] = hits_limit
    _quota_usage["date_utc"] = today_utc
    _quota_usage["updated_at"] = updated_at
    r = cricket_cache._get_redis()
    if r is not None:
        try:
            r.set(REDIS_QUOTA_USAGE_KEY, json.dumps(_quota_usage), ex=86400)
        except Exception as exc:
            cricket_cache._drop_redis(exc)

    # Proactively trip the quota breaker until next UTC midnight as soon as hitsToday
    # reaches hitsLimit so subsequent calls never overshoot the daily cap (e.g. 114/100).
    eff_today = _quota_usage.get("hits_today")
    eff_limit = _quota_usage.get("hits_limit")
    if isinstance(eff_today, int) and isinstance(eff_limit, int) and eff_limit > 0 and eff_today >= eff_limit:
        _mark_quota_exceeded(
            f"Daily quota reached ({eff_today}/{eff_limit}).",
            cooldown_seconds=_seconds_until_next_utc_day(),
        )


def get_quota_usage() -> dict[str, Any]:
    """Return latest known daily quota consumption and remaining budget."""
    settings = get_settings()
    today_utc = datetime.now(timezone.utc).date().isoformat()
    data: dict[str, Any] = dict(_quota_usage)
    r = cricket_cache._get_redis()
    if r is not None:
        try:
            raw = r.get(REDIS_QUOTA_USAGE_KEY)
            if raw:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    data = parsed
        except Exception as exc:
            cricket_cache._drop_redis(exc)

    if data.get("date_utc") and data.get("date_utc") != today_utc:
        hits_today = 0
        hits_limit = data.get("hits_limit") or settings.cricket_default_daily_limit
    else:
        hits_today = data.get("hits_today")
        hits_limit = data.get("hits_limit") or settings.cricket_default_daily_limit

    hits_remaining = (
        max(0, int(hits_limit) - int(hits_today))
        if isinstance(hits_today, int) and isinstance(hits_limit, int)
        else None
    )
    reserve = max(0, int(settings.cricket_daily_hit_reserve))
    return {
        "hits_today": hits_today,
        "hits_limit": hits_limit,
        "hits_remaining": hits_remaining,
        "sync_reserve_hits": reserve,
        "sync_budget_available": (
            hits_remaining > reserve if isinstance(hits_remaining, int) else True
        ),
        "updated_at": data.get("updated_at"),
    }


def reset_quota_state() -> None:
    _quota_state["exceeded"] = False
    _quota_state["cooldown_until"] = 0.0
    _quota_state["reason"] = ""
    _quota_state["detected_at"] = None
    _quota_usage["hits_today"] = None
    _quota_usage["hits_limit"] = None
    _quota_usage["date_utc"] = None
    _quota_usage["updated_at"] = None
    _provider_cooldown["active"] = False
    _provider_cooldown["until_epoch"] = 0.0
    _provider_cooldown["reason"] = ""
    _provider_cooldown["detected_at"] = None
    r = cricket_cache._get_redis()
    if r is not None:
        try:
            r.delete(REDIS_QUOTA_KEY, REDIS_QUOTA_USAGE_KEY, REDIS_COOLDOWN_KEY)
        except Exception as exc:
            cricket_cache._drop_redis(exc)


def _clear_provider_cooldown() -> None:
    _provider_cooldown["active"] = False
    _provider_cooldown["until_epoch"] = 0.0
    _provider_cooldown["reason"] = ""
    _provider_cooldown["detected_at"] = None
    r = cricket_cache._get_redis()
    if r is not None:
        try:
            r.delete(REDIS_COOLDOWN_KEY)
        except Exception as exc:
            cricket_cache._drop_redis(exc)


def _parse_cooldown_seconds(msg: str) -> int | None:
    """Detect CricAPI temporary blocks like 'Blocked for 15 minutes' and return duration in seconds."""
    low = (msg or "").lower()
    m = re.search(
        r"blocked\s+(?:for\s+)?(\d+)\s*(second|sec|minute|min|hour|hr)s?",
        low,
    )
    if m:
        qty = max(1, int(m.group(1)))
        unit = m.group(2)
        if unit.startswith("h"):
            return qty * 3600
        if unit.startswith("m"):
            return qty * 60
        return qty
    if any(
        phrase in low
        for phrase in (
            "blocked for",
            "temporarily blocked",
            "too many requests",
            "try again after",
            "try again in",
        )
    ):
        return QUOTA_COOLDOWN_SECONDS
    return None


def _mark_provider_cooldown(reason: str, duration_seconds: int = QUOTA_COOLDOWN_SECONDS) -> None:
    now_epoch = time.time()
    ttl = max(60, int(duration_seconds))
    until_epoch = now_epoch + ttl
    detected_at = datetime.fromtimestamp(now_epoch, tz=timezone.utc).isoformat()
    _provider_cooldown["active"] = True
    _provider_cooldown["until_epoch"] = until_epoch
    _provider_cooldown["reason"] = reason
    _provider_cooldown["detected_at"] = detected_at
    r = cricket_cache._get_redis()
    if r is not None:
        try:
            r.set(
                REDIS_COOLDOWN_KEY,
                json.dumps(
                    {
                        "active": True,
                        "until_epoch": until_epoch,
                        "reason": reason,
                        "detected_at": detected_at,
                    }
                ),
                ex=ttl,
            )
        except Exception as exc:
            cricket_cache._drop_redis(exc)
    logger.warning("CricketData.org temporary cooldown active for %ss: %s", ttl, reason)


def get_cooldown_status() -> dict[str, Any]:
    """Return current provider temporary cooldown state (separate from daily quota)."""
    now_epoch = time.time()
    r = cricket_cache._get_redis()
    if r is not None:
        try:
            raw = r.get(REDIS_COOLDOWN_KEY)
            if raw:
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and parsed.get("active"):
                    until_ep = float(parsed.get("until_epoch") or 0.0)
                    if until_ep > now_epoch:
                        _provider_cooldown["active"] = True
                        _provider_cooldown["until_epoch"] = until_ep
                        _provider_cooldown["reason"] = str(parsed.get("reason") or "")
                        _provider_cooldown["detected_at"] = parsed.get("detected_at")
                    else:
                        _clear_provider_cooldown()
        except Exception as exc:
            cricket_cache._drop_redis(exc)

    if _provider_cooldown["active"] and _provider_cooldown["until_epoch"] <= now_epoch:
        _clear_provider_cooldown()

    active = bool(_provider_cooldown["active"])
    until_ep = float(_provider_cooldown["until_epoch"]) if active else 0.0
    remaining = max(0, int(round(until_ep - now_epoch))) if active else 0
    return {
        "cooldown_active": active,
        "cooldown_until": (
            datetime.fromtimestamp(until_ep, tz=timezone.utc).isoformat() if active else None
        ),
        "cooldown_remaining_seconds": remaining,
        "cooldown_reason": (_provider_cooldown["reason"] or None) if active else None,
        "cooldown_detected_at": _provider_cooldown["detected_at"] if active else None,
    }


def _is_provider_cooldown_active() -> bool:
    return bool(get_cooldown_status()["cooldown_active"])


def is_provider_available() -> tuple[bool, str | None]:
    """Return (available, reason) checking BOTH temporary cooldown and daily quota."""
    cd = get_cooldown_status()
    if cd["cooldown_active"]:
        mins = max(1, (cd["cooldown_remaining_seconds"] + 59) // 60)
        return (
            False,
            f"Provider temporary cooldown active ({cd['cooldown_reason'] or 'blocked'}). "
            f"Retry allowed in ~{mins} min.",
        )
    if _is_quota_breaker_active():
        return (
            False,
            _quota_state["reason"]
            or "Daily CricketData.org API quota reached (100 hits/day).",
        )
    return True, None


def _is_quota_exceeded_message(msg: str) -> bool:
    low = (msg or "").lower()
    return any(
        phrase in low
        for phrase in (
            "hits today exceeded",
            "hits limit",
            "quota exceeded",
            "rate limit",
            "limit reached",
            "exceeded your quota",
        )
    )


def _load_quota_state_from_redis() -> dict[str, Any] | None:
    r = cricket_cache._get_redis()
    if r is None:
        return None
    try:
        raw = r.get(REDIS_QUOTA_KEY)
        if not raw:
            return None
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and parsed.get("exceeded"):
            return parsed
        return None
    except Exception as exc:
        cricket_cache._drop_redis(exc)
        return None


def _mark_quota_exceeded(reason: str, *, cooldown_seconds: int | None = None) -> None:
    detected_at = datetime.now(timezone.utc).isoformat()
    ttl = max(60, int(cooldown_seconds if cooldown_seconds is not None else QUOTA_COOLDOWN_SECONDS))
    _quota_state["exceeded"] = True
    _quota_state["cooldown_until"] = time.monotonic() + ttl
    _quota_state["reason"] = reason
    _quota_state["detected_at"] = detected_at
    r = cricket_cache._get_redis()
    if r is not None:
        try:
            r.set(
                REDIS_QUOTA_KEY,
                json.dumps(
                    {
                        "exceeded": True,
                        "reason": reason,
                        "detected_at": detected_at,
                    }
                ),
                ex=ttl,
            )
        except Exception as exc:
            cricket_cache._drop_redis(exc)
    logger.warning("CricketData.org quota breaker tripped for %ss: %s", ttl, reason)


def _is_quota_breaker_active() -> bool:
    today_utc = datetime.now(timezone.utc).date().isoformat()
    # If recorded usage belongs to a previous UTC day, CricAPI has reset daily hits;
    # clear only the breaker flag so background sync resumes automatically.
    usage_date = _quota_usage.get("date_utc")
    if usage_date and usage_date != today_utc and _quota_state["exceeded"]:
        _clear_quota_breaker()
        return False

    # Same-day hard cap: even if a temporary cooldown expires, never probe upstream
    # again on the same UTC day when hits_today >= hits_limit.
    eff_today = _quota_usage.get("hits_today")
    eff_limit = _quota_usage.get("hits_limit")
    if (
        (usage_date is None or usage_date == today_utc)
        and isinstance(eff_today, int)
        and isinstance(eff_limit, int)
        and eff_limit > 0
        and eff_today >= eff_limit
    ):
        _quota_state["exceeded"] = True
        if not _quota_state["reason"]:
            _quota_state["reason"] = f"Daily quota reached ({eff_today}/{eff_limit})."
        return True

    redis_state = _load_quota_state_from_redis()
    if redis_state is not None:
        _quota_state["exceeded"] = True
        _quota_state["reason"] = str(redis_state.get("reason") or "")
        _quota_state["detected_at"] = redis_state.get("detected_at")
        return True
    if _quota_state["exceeded"] and time.monotonic() < _quota_state["cooldown_until"]:
        return True
    if _quota_state["exceeded"]:
        # Preserve recorded usage when cooldown expires so same-day exhaustion isn't forgotten.
        _clear_quota_breaker()
    return False


def _check_quota_breaker(*, estimated_hits: int = 1) -> None:
    cd = get_cooldown_status()
    if cd["cooldown_active"]:
        mins = max(1, (cd["cooldown_remaining_seconds"] + 59) // 60)
        raise ProviderCooldownError(
            f"CricketData.org temporarily paused ({cd['cooldown_reason'] or 'blocked'}). "
            f"Upstream requests are paused for ~{mins} min to avoid extending the block."
        )
    if _is_quota_breaker_active():
        raise QuotaExceededError(
            "Daily CricketData.org API quota reached (100 hits/day). "
            "Your API key is valid — upstream requests are temporarily paused to protect your quota."
        )
    if estimated_hits > 1:
        usage = get_quota_usage()
        remaining = usage.get("hits_remaining")
        if isinstance(remaining, int) and remaining < estimated_hits:
            raise QuotaExceededError(
                f"Insufficient daily CricketData.org quota remaining ({remaining} left, "
                f"requires {estimated_hits}). Upstream request paused to prevent quota overrun."
            )


def get_quota_status() -> dict[str, Any]:
    active = _is_quota_breaker_active()
    usage = get_quota_usage()
    return {
        "quota_exceeded": active,
        "detected_at": _quota_state["detected_at"] if active else None,
        "reason": (_quota_state["reason"] or None) if active else None,
        **usage,
    }


async def _coalesce(key: str, factory):
    """Deduplicate concurrent identical upstream requests."""
    existing = _inflight_tasks.get(key)
    if existing is not None and not existing.done():
        return await existing

    task = asyncio.create_task(factory())
    _inflight_tasks[key] = task
    try:
        return await task
    finally:
        if _inflight_tasks.get(key) is task:
            _inflight_tasks.pop(key, None)


def _is_key_configured(raw_key: str) -> bool:
    key = (raw_key or "").strip()
    return bool(key) and not key.lower().startswith("your-")


def _parse_match_datetime_utc(date_gmt: str | None, date_str: str | None = None) -> datetime | None:
    """Parse CricAPI dateTimeGMT (assumed UTC if naive) into a timezone-aware UTC datetime."""
    raw = (date_gmt or "").strip()
    if raw:
        iso = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        try:
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            pass
    raw_date = (date_str or "").strip()
    if len(raw_date) >= 10:
        try:
            d = datetime.fromisoformat(raw_date[:10])
            return d.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def _get_match_date_ist(match: dict[str, Any]) -> str | None:
    """Return the match's calendar date (YYYY-MM-DD) in Asia/Kolkata."""
    dt_utc = _parse_match_datetime_utc(match.get("date_gmt"))
    if dt_utc is not None:
        return dt_utc.astimezone(IST).date().isoformat()
    raw_date = str(match.get("date") or "").strip()
    if len(raw_date) >= 10:
        return raw_date[:10]
    return None


def _format_start_time_ist(date_gmt: str | None) -> str | None:
    """Return human-friendly IST ISO timestamp when dateTimeGMT is available."""
    dt_utc = _parse_match_datetime_utc(date_gmt)
    if dt_utc is None:
        return None
    return dt_utc.astimezone(IST).isoformat()


def _infer_format(match_type: str, name: str, series_name: str) -> str:
    fmt = (match_type or "").strip().lower()
    if fmt and fmt != "unknown":
        return fmt
    combined = f"{name} {series_name}"
    if re.search(r"\bodi\b", combined, re.IGNORECASE):
        return "odi"
    if re.search(r"\bt20i?\b", combined, re.IGNORECASE):
        return "t20"
    if re.search(r"\btest\b", combined, re.IGNORECASE):
        return "test"
    return "unknown"


def _classify_scope(name: str, series_name: str, match_type: str = "") -> str:
    """Classify match scope honestly using competition/series metadata, never format alone.

    Precedence: franchise -> domestic -> international -> unknown.
    Ensures ILT20 ("International League T20") is 'franchise' and
    Vijay Hazare Trophy ("odi" format) is 'domestic'.
    """
    combined = f"{series_name} {name}".strip()
    if not combined:
        return "unknown"
    if _FRANCHISE_RE.search(combined):
        return "franchise"
    if _DOMESTIC_RE.search(combined):
        return "domestic"
    if _INTERNATIONAL_RE.search(combined):
        return "international"
    return "unknown"


def _normalize_status(
    raw_status: str,
    match_started: bool,
    match_ended: bool,
    date_gmt: str | None = None,
    *,
    now_utc: datetime | None = None,
) -> str:
    lower = (raw_status or "").lower()
    if any(k in lower for k in ("postponed", "rescheduled")):
        return "upcoming"
    if match_ended or any(
        k in lower for k in ("won", "drawn", "tied", "no result", "abandoned", "match cancelled", "cancelled", "result")
    ):
        return "completed"
    # Provider occasionally marks "Match starts at ..." fixtures with matchStarted=True.
    if any(
        k in lower
        for k in ("match starts at", "match not started", "yet to begin", "starts at ")
    ):
        return "upcoming"
    dt_utc = _parse_match_datetime_utc(date_gmt)
    ref_now = now_utc or datetime.now(timezone.utc)
    if not match_started and dt_utc is not None and dt_utc > ref_now:
        return "upcoming"
    if match_started or any(
        k in lower for k in ("live", "stumps", "innings break", "need ", "trail", "lead", "opt to ", "elected to ")
    ):
        return "live"
    return "upcoming"


def _extract_series_from_name(name: str) -> str:
    parts = [p.strip() for p in (name or "").split(",") if p.strip()]
    if len(parts) >= 4 and parts[-1].isdigit() and len(parts[-1]) == 4:
        return f"{parts[-2]}, {parts[-1]}"
    if len(parts) >= 3:
        return parts[-1]
    return ""


def _normalize_cricapi_match(
    raw: dict[str, Any],
    *,
    fallback_id: str = "",
    default_series: str = "",
) -> dict[str, Any]:
    name = str(raw.get("name") or "").strip()
    raw_match_type = str(raw.get("matchType") or "unknown").lower()
    series_name = (
        str(raw.get("series_name") or raw.get("series") or "").strip()
        or (default_series or "").strip()
        or _extract_series_from_name(name)
    )
    match_type = _infer_format(raw_match_type, name, series_name)
    status_text = str(raw.get("status") or "").strip()
    match_started = bool(raw.get("matchStarted"))
    match_ended = bool(raw.get("matchEnded"))
    teams = raw.get("teams") if isinstance(raw.get("teams"), list) else []
    team_info = raw.get("teamInfo") if isinstance(raw.get("teamInfo"), list) else []
    score_list = raw.get("score") if isinstance(raw.get("score"), list) else []

    scores = []
    for s in score_list:
        if isinstance(s, dict):
            scores.append(
                {
                    "innings": str(s.get("inning") or "").strip(),
                    "runs": s.get("r"),
                    "wickets": s.get("w"),
                    "overs": s.get("o"),
                }
            )

    normalized_team_info = [
        {
            "name": str(t.get("name") or "").strip(),
            "short_name": str(t.get("shortname") or "").strip(),
            "img": str(t.get("img") or "").strip() or None,
        }
        for t in team_info
        if isinstance(t, dict)
    ]

    date_str = str(raw.get("date") or "").strip()
    date_gmt = str(raw.get("dateTimeGMT") or "").strip()
    match_id = str(raw.get("id") or "").strip() or (fallback_id or "").strip()
    series_id = str(raw.get("series_id") or "").strip() or None
    date_ist = _get_match_date_ist({"date_gmt": date_gmt, "date": date_str})
    start_time_ist = _format_start_time_ist(date_gmt)

    return {
        "id": match_id,
        "series_id": series_id,
        "name": name,
        "series": series_name or None,
        "format": match_type,
        "scope": _classify_scope(name, series_name, match_type),
        "status": _normalize_status(status_text, match_started, match_ended, date_gmt),
        "status_text": status_text,
        "venue": str(raw.get("venue") or "").strip() or None,
        "date": date_str or None,
        "date_gmt": date_gmt or None,
        "date_ist": date_ist,
        "start_time_ist": start_time_ist,
        "teams": [str(t).strip() for t in teams if str(t).strip()],
        "team_info": normalized_team_info,
        "scores": scores,
        "match_started": match_started,
        "match_ended": match_ended,
        "is_demo": False,
    }


def _refresh_derived_fields(match: dict[str, Any]) -> dict[str, Any]:
    """Recompute scope, format, date_ist, and start_time_ist on cached match dicts."""
    name = str(match.get("name") or "")
    series = str(match.get("series") or "")
    fmt = _infer_format(str(match.get("format") or "unknown"), name, series)
    date_gmt = match.get("date_gmt")
    date_str = match.get("date")
    return {
        **match,
        "format": fmt,
        "scope": _classify_scope(name, series, fmt),
        "date_ist": _get_match_date_ist({"date_gmt": date_gmt, "date": date_str}),
        "start_time_ist": _format_start_time_ist(date_gmt),
        "is_demo": False,
    }


def _normalize_scorecard_innings(raw_scorecard: Any) -> tuple[list[dict[str, Any]], bool]:
    """Normalize CricAPI scorecard innings and report whether real detail is present."""
    if not isinstance(raw_scorecard, list):
        return [], False

    normalized: list[dict[str, Any]] = []
    has_detail = False

    for idx, inn in enumerate(raw_scorecard):
        if not isinstance(inn, dict):
            continue
        batting = [b for b in (inn.get("batting") or []) if isinstance(b, dict)] if isinstance(inn.get("batting"), list) else []
        bowling = [bw for bw in (inn.get("bowling") or []) if isinstance(bw, dict)] if isinstance(inn.get("bowling"), list) else []
        extras = inn.get("extras") if isinstance(inn.get("extras"), dict) else None
        totals = inn.get("totals") if isinstance(inn.get("totals"), dict) else None

        raw_fow = inn.get("fallOfWickets") if isinstance(inn.get("fallOfWickets"), list) else inn.get("fow")
        fow = raw_fow if isinstance(raw_fow, list) else []

        if batting or bowling:
            has_detail = True

        inning_title = str(inn.get("inning") or "").strip() or f"Innings {idx + 1}"
        normalized.append(
            {
                "inning": inning_title,
                "batting": batting,
                "bowling": bowling,
                "extras": extras,
                "totals": totals,
                "fallOfWickets": fow,
            }
        )

    return normalized, has_detail


def _filter_matches(
    matches: list[dict[str, Any]],
    *,
    category: str = "all",
    scope: str = "all",
    match_format: str = "all",
    query: str = "",
    today_ist: str | None = None,
) -> list[dict[str, Any]]:
    current_today_ist = today_ist or datetime.now(IST).date().isoformat()
    q = query.strip().lower()
    cat = category.lower()
    sc = scope.lower()
    fmt = match_format.lower()

    out = []
    for m in matches:
        if cat == "live" and m["status"] != "live":
            continue
        if cat == "upcoming":
            if m["status"] != "upcoming":
                continue
            dt_utc = _parse_match_datetime_utc(m.get("date_gmt"), m.get("date"))
            if dt_utc is not None and dt_utc < datetime.now(timezone.utc):
                continue
        if cat == "completed" and m["status"] != "completed":
            continue
        if cat == "today":
            m_date = m.get("date_ist") or _get_match_date_ist(m) or ""
            if m_date != current_today_ist and m["status"] != "live":
                continue

        if sc in ("international", "domestic", "franchise", "unknown") and m["scope"] != sc:
            continue

        if fmt != "all" and m["format"] != fmt:
            continue

        if q:
            haystack = " ".join(
                [
                    m.get("name") or "",
                    m.get("series") or "",
                    m.get("venue") or "",
                    " ".join(m.get("teams") or []),
                ]
            ).lower()
            if q not in haystack:
                continue

        out.append(m)
    return out


async def _get_json_with_retry(
    url: str,
    params: dict[str, Any],
    *,
    timeout_s: float = 8.0,
    retries: int = 2,
) -> dict[str, Any]:
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                resp = await client.get(url, params=params)
                if resp.status_code == 429:
                    _mark_quota_exceeded("HTTP 429 rate/quota limit reached.")
                    raise QuotaExceededError(
                        "Daily API quota or rate limit reached. Your API key is valid — "
                        "please wait before retrying."
                    )
                resp.raise_for_status()
                payload = resp.json()
                if isinstance(payload, dict):
                    record_quota_usage_from_payload(payload)
                if isinstance(payload, dict) and payload.get("status") == "failure":
                    reason = str(payload.get("reason") or "Provider returned failure status.")
                    cooldown_s = _parse_cooldown_seconds(reason)
                    if cooldown_s is not None:
                        _mark_provider_cooldown(reason, cooldown_s)
                        raise ProviderCooldownError(
                            f"CricketData.org temporarily blocked requests ({reason}). "
                            "Upstream requests are paused until the cooldown expires."
                        )
                    if _is_quota_exceeded_message(reason):
                        low_reason = reason.lower()
                        is_daily = "hits today" in low_reason or "hits limit" in low_reason
                        _mark_quota_exceeded(
                            reason,
                            cooldown_seconds=_seconds_until_next_utc_day() if is_daily else QUOTA_COOLDOWN_SECONDS,
                        )
                        raise QuotaExceededError(
                            "Daily CricketData.org API quota reached (100 hits/day). "
                            "Your API key is valid — upstream requests are temporarily paused."
                        )
                    raise RuntimeError(f"External API error: {reason}")
                return payload
        except (QuotaExceededError, ProviderCooldownError, RuntimeError):
            raise
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                await asyncio.sleep(0.3 * (2**attempt))
    raise RuntimeError(f"External API request failed: {type(last_exc).__name__}")


def get_provider_status() -> dict[str, Any]:
    settings = get_settings()
    from app.services.fixture_sync import fixture_sync_manager

    sync_meta = fixture_sync_manager.get_sync_status()
    backend = cricket_cache.backend_name
    quota = get_quota_status()
    cooldown = get_cooldown_status()
    provider_avail, provider_block_reason = is_provider_available()
    return {
        "provider": settings.cricket_api_provider,
        "cricket_api_configured": _is_key_configured(settings.cricket_api_key),
        "news_api_configured": _is_key_configured(settings.news_api_key),
        "provider_available": provider_avail,
        "provider_block_reason": provider_block_reason,
        "cache_backend": backend,
        "cache_fallback_reason": None if backend == "redis" else _last_redis_error,
        "cache_ttl_seconds": max(settings.cricket_cache_ttl_seconds, MATCH_LIST_MIN_TTL_SECONDS),
        "upcoming_cache_ttl_seconds": UPCOMING_MATCHES_CACHE_TTL_SECONDS,
        "timezone": "Asia/Kolkata",
        "quota": quota,
        "cooldown": cooldown,
        "sync": sync_meta,
        "supported_categories": ["all", "live", "today", "upcoming", "completed"],
        "supported_scopes": ["all", "international", "domestic", "franchise", "unknown"],
        "supported_formats": ["all", "test", "odi", "t20"],
    }


def _compute_category_counts(matches: list[dict[str, Any]], *, today_ist: str | None = None) -> dict[str, int]:
    ref_today = today_ist or datetime.now(IST).date().isoformat()
    return {
        "all": len(matches),
        "live": len(_filter_matches(matches, category="live", today_ist=ref_today)),
        "today": len(_filter_matches(matches, category="today", today_ist=ref_today)),
        "upcoming": len(_filter_matches(matches, category="upcoming", today_ist=ref_today)),
        "completed": len(_filter_matches(matches, category="completed", today_ist=ref_today)),
    }


MAX_CURRENT_MATCH_PAGES = 4
MAX_UPCOMING_MATCH_PAGES = 2
MAX_INTERNATIONAL_SERIES_INFO = 3
PAGE_SIZE = 25


async def _fetch_all_current_matches(base: str, api_key: str) -> list[dict[str, Any]]:
    """Fetch up to configured pages of /currentMatches, deduplicated by id."""
    settings = get_settings()
    max_pages = max(1, min(MAX_CURRENT_MATCH_PAGES, int(settings.cricket_live_max_pages)))
    seen_ids: set[str] = set()
    normalized: list[dict[str, Any]] = []
    offset = 0

    for _page in range(max_pages):
        data = await _get_json_with_retry(
            f"{base}/currentMatches",
            {"apikey": api_key, "offset": offset},
        )
        items = data.get("data") if isinstance(data.get("data"), list) else []
        if not items:
            break

        for raw in items:
            if not isinstance(raw, dict):
                continue
            mid = str(raw.get("id") or "").strip()
            if mid and mid in seen_ids:
                continue
            if mid:
                seen_ids.add(mid)
            normalized.append(_normalize_cricapi_match(raw))

        info = data.get("info") if isinstance(data.get("info"), dict) else {}
        total_rows = info.get("totalRows")
        offset += len(items)
        if isinstance(total_rows, int) and total_rows > 0 and offset >= total_rows:
            break
        if len(items) < PAGE_SIZE:
            break

    return normalized


async def _fetch_upcoming_international_from_series(
    base: str,
    api_key: str,
    now_utc: datetime,
) -> list[dict[str, Any]]:
    """Fetch soonest upcoming international fixtures via /series + /series_info (quota-conscious).

    /v1/matches is grouped by series/recency, so domestic tournaments like Vijay Hazare Trophy
    fill the first several pages and push international tours further down. Using /series (1 hit)
    + /series_info for the top upcoming international series retrieves genuine international
    fixtures in only 1 + MAX_INTERNATIONAL_SERIES_INFO hits per cache cycle.
    """
    today_ist = now_utc.astimezone(IST).date().isoformat()
    series_resp = await _get_json_with_retry(
        f"{base}/series",
        {"apikey": api_key, "offset": 0},
    )
    series_items = series_resp.get("data") if isinstance(series_resp.get("data"), list) else []

    candidates: list[tuple[str, str, str]] = []
    seen_names: set[str] = set()
    for s in series_items:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id") or "").strip()
        sname = str(s.get("name") or "").strip()
        start_date = str(s.get("startDate") or "").strip()
        match_count = s.get("matches")
        if not sid or not sname:
            continue
        if isinstance(match_count, int) and match_count <= 0:
            continue
        # Require valid ISO startDate >= today_ist so we pick genuinely upcoming series.
        if len(start_date) < 10 or not re.match(r"^\d{4}-\d{2}-\d{2}$", start_date[:10]):
            continue
        if start_date[:10] < today_ist:
            continue
        if _classify_scope(sname, sname) != "international":
            continue
        norm_key = sname.lower()
        if norm_key in seen_names:
            continue
        seen_names.add(norm_key)
        candidates.append((start_date[:10], sid, sname))

    candidates.sort(key=lambda item: item[0])
    picked = candidates[:MAX_INTERNATIONAL_SERIES_INFO]

    intl_upcoming: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for _start, sid, sname in picked:
        try:
            _check_quota_breaker()
            info_resp = await _get_json_with_retry(
                f"{base}/series_info",
                {"apikey": api_key, "id": sid},
            )
        except QuotaExceededError:
            break
        except RuntimeError:
            continue

        info_data = info_resp.get("data") if isinstance(info_resp.get("data"), dict) else {}
        info_meta = info_data.get("info") if isinstance(info_data.get("info"), dict) else {}
        resolved_series = str(info_meta.get("name") or sname).strip()
        match_list = info_data.get("matchList") if isinstance(info_data.get("matchList"), list) else []

        for raw in match_list:
            if not isinstance(raw, dict):
                continue
            mid = str(raw.get("id") or "").strip()
            if mid and mid in seen_ids:
                continue
            norm = _normalize_cricapi_match(raw, default_series=resolved_series)
            if not norm.get("series_id"):
                norm["series_id"] = sid
            if norm["status"] != "upcoming":
                continue
            dt_utc = _parse_match_datetime_utc(norm.get("date_gmt"), norm.get("date"))
            if dt_utc is not None and dt_utc < now_utc:
                continue
            if mid:
                seen_ids.add(mid)
            intl_upcoming.append(norm)

    return intl_upcoming


async def _fetch_upcoming_matches(base: str, api_key: str) -> list[dict[str, Any]]:
    """Fetch genuine upcoming fixtures from /matches plus soonest international series via /series_info."""
    seen_ids: set[str] = set()
    upcoming: list[dict[str, Any]] = []
    now_utc = datetime.now(timezone.utc)
    offset = 0

    for _page in range(MAX_UPCOMING_MATCH_PAGES):
        data = await _get_json_with_retry(
            f"{base}/matches",
            {"apikey": api_key, "offset": offset},
        )
        items = data.get("data") if isinstance(data.get("data"), list) else []
        if not items:
            break

        for raw in items:
            if not isinstance(raw, dict):
                continue
            mid = str(raw.get("id") or "").strip()
            if mid and mid in seen_ids:
                continue
            norm = _normalize_cricapi_match(raw)
            if norm["status"] != "upcoming":
                continue
            dt_utc = _parse_match_datetime_utc(norm.get("date_gmt"), norm.get("date"))
            if dt_utc is not None and dt_utc < now_utc:
                continue
            if mid:
                seen_ids.add(mid)
            upcoming.append(norm)

        info = data.get("info") if isinstance(data.get("info"), dict) else {}
        total_rows = info.get("totalRows")
        offset += len(items)
        if isinstance(total_rows, int) and total_rows > 0 and offset >= total_rows:
            break
        if len(items) < PAGE_SIZE:
            break

    # Supplement with upcoming international series so domestic tournaments
    # filling /matches pages 0-1 never hide upcoming international cricket.
    try:
        intl_fixtures = await _fetch_upcoming_international_from_series(base, api_key, now_utc)
        for m in intl_fixtures:
            mid = str(m.get("id") or "").strip()
            if mid and mid in seen_ids:
                continue
            if mid:
                seen_ids.add(mid)
            upcoming.append(m)
    except QuotaExceededError:
        pass
    except RuntimeError:
        pass

    upcoming.sort(key=lambda m: m.get("date_gmt") or m.get("date") or "9999-99-99")
    return upcoming


def _merge_matches(
    current_matches: list[dict[str, Any]],
    upcoming_matches: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge current and upcoming match lists deduplicated by id (current wins for freshness)."""
    seen_ids: set[str] = set()
    merged: list[dict[str, Any]] = []

    for m in current_matches:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or "").strip()
        if mid and mid in seen_ids:
            continue
        if mid:
            seen_ids.add(mid)
        merged.append(_refresh_derived_fields(m))

    for m in upcoming_matches:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or "").strip()
        if mid and mid in seen_ids:
            continue
        if mid:
            seen_ids.add(mid)
        merged.append(_refresh_derived_fields(m))

    return merged


async def fetch_external_matches(
    *,
    category: str = "all",
    scope: str = "all",
    match_format: str = "all",
    query: str = "",
) -> dict[str, Any]:
    settings = get_settings()
    if not _is_key_configured(settings.cricket_api_key):
        return {
            "configured": False,
            "provider": settings.cricket_api_provider,
            "matches": [],
            "total": 0,
            "counts": {"all": 0, "live": 0, "today": 0, "upcoming": 0, "completed": 0},
            "cached": False,
            "upcoming_available": False,
            "message": (
                "Real cricket API key is not configured yet. Add CRICKET_API_KEY "
                "to .env to load live international and domestic matches. "
                "The AI DEMO match remains available under the AI DEMO tab."
            ),
        }

    cache_key = "cricapi:currentMatches"
    upcoming_cache_key = "cricapi:upcomingMatches"
    base = settings.cricket_api_base_url.rstrip("/")
    ttl = max(settings.cricket_cache_ttl_seconds, MATCH_LIST_MIN_TTL_SECONDS)

    from app.services.fixture_sync import fixture_sync_manager

    synced_fixtures = fixture_sync_manager.get_synced_fixtures()
    current_matches = cricket_cache.get(cache_key)
    cached_current = current_matches is not None
    stale = False
    quota_exceeded = False
    cooldown_active = False
    notice_message: str | None = None

    if current_matches is None:
        # Check BOTH provider cooldown and daily quota before attempting any upstream call.
        cooldown_state = get_cooldown_status()
        quota_state = get_quota_status()
        if cooldown_state.get("cooldown_active"):
            current_matches = cricket_cache.get_stale(cache_key) or []
            cached_current = len(current_matches) > 0
            stale = True
            cooldown_active = True
            mins = max(1, (cooldown_state["cooldown_remaining_seconds"] + 59) // 60)
            notice_message = (
                f"CricketData.org temporarily paused ({cooldown_state['cooldown_reason'] or 'blocked'}). "
                f"Upstream requests are paused for ~{mins} min. "
                + (
                    "Showing last cached matches."
                    if (current_matches or synced_fixtures)
                    else "Cached match data will appear automatically once cooldown expires."
                )
            )
        elif quota_state.get("quota_exceeded"):
            current_matches = cricket_cache.get_stale(cache_key) or []
            cached_current = len(current_matches) > 0
            stale = True
            quota_exceeded = True
            notice_message = (
                "Daily CricketData.org API quota reached (100 hits/day). "
                "Your API key is valid — upstream requests are temporarily paused. "
                + (
                    "Showing last cached matches."
                    if (current_matches or synced_fixtures)
                    else "Cached match data will appear automatically once quota resets."
                )
            )
        else:
            try:
                _check_quota_breaker()
                current_matches = await _coalesce(
                    cache_key,
                    lambda: _fetch_all_current_matches(base, settings.cricket_api_key),
                )
                cricket_cache.set(cache_key, current_matches, ttl)
            except ProviderCooldownError as exc:
                current_matches = cricket_cache.get_stale(cache_key) or []
                cached_current = len(current_matches) > 0
                stale = True
                cooldown_active = True
                notice_message = f"{exc} " + (
                    "Showing last cached matches."
                    if (current_matches or synced_fixtures)
                    else "Cached match data will appear automatically once cooldown expires."
                )
            except QuotaExceededError as exc:
                current_matches = cricket_cache.get_stale(cache_key) or []
                cached_current = len(current_matches) > 0
                stale = True
                quota_exceeded = True
                notice_message = f"{exc} " + (
                    "Showing last cached matches."
                    if (current_matches or synced_fixtures)
                    else "Cached match data will appear automatically once quota resets."
                )
            except RuntimeError as exc:
                stale_matches = cricket_cache.get_stale(cache_key)
                if stale_matches is None and not synced_fixtures:
                    raise
                current_matches = stale_matches or []
                cached_current = len(current_matches) > 0
                stale = True
                notice_message = f"Live provider temporarily unavailable ({exc}). Showing cached matches."

    # Never trigger redundant /matches + /series + /series_info bursts from HTTP requests
    # when the background sync manager already maintains synchronized fixtures.
    upcoming_matches = cricket_cache.get(upcoming_cache_key)
    cached_upcoming = upcoming_matches is not None
    if upcoming_matches is None:
        upcoming_matches = cricket_cache.get_stale(upcoming_cache_key) or []
        cached_upcoming = len(upcoming_matches) > 0
        if not synced_fixtures and not upcoming_matches and not quota_exceeded and not cooldown_active:
            # Cold-start fallback only when NO background-synced fixtures exist yet.
            try:
                _check_quota_breaker()
                upcoming_matches = await _coalesce(
                    upcoming_cache_key,
                    lambda: _fetch_upcoming_matches(base, settings.cricket_api_key),
                )
                cricket_cache.set(upcoming_cache_key, upcoming_matches, UPCOMING_MATCHES_CACHE_TTL_SECONDS)
                cached_upcoming = True
            except ProviderCooldownError as exc:
                upcoming_matches = cricket_cache.get_stale(upcoming_cache_key) or []
                cached_upcoming = len(upcoming_matches) > 0
                stale = True
                cooldown_active = True
                if not notice_message:
                    notice_message = f"{exc} Showing cached match data."
            except QuotaExceededError as exc:
                upcoming_matches = cricket_cache.get_stale(upcoming_cache_key) or []
                cached_upcoming = len(upcoming_matches) > 0
                stale = True
                quota_exceeded = True
                if not notice_message:
                    notice_message = f"{exc} Showing cached match data."
            except RuntimeError:
                upcoming_matches = cricket_cache.get_stale(upcoming_cache_key) or []
                cached_upcoming = len(upcoming_matches) > 0

    all_matches = _merge_matches(current_matches or [], (synced_fixtures or []) + (upcoming_matches or []))
    today_ist = datetime.now(IST).date().isoformat()
    sync_meta = fixture_sync_manager.get_sync_status()

    filtered = _filter_matches(
        all_matches,
        category=category,
        scope=scope,
        match_format=match_format,
        query=query,
        today_ist=today_ist,
    )
    scoped_for_counts = _filter_matches(
        all_matches,
        category="all",
        scope=scope,
        match_format=match_format,
        query=query,
        today_ist=today_ist,
    )
    counts = _compute_category_counts(scoped_for_counts, today_ist=today_ist)
    upcoming_available = counts["upcoming"] > 0

    if category == "upcoming" and not upcoming_available and not notice_message:
        notice_message = (
            "No genuine upcoming fixtures were returned by CricketData.org right now. "
            "Krikbuzz Live never fabricates upcoming matches."
        )

    return {
        "configured": True,
        "provider": settings.cricket_api_provider,
        "matches": filtered,
        "total": len(filtered),
        "counts": counts,
        "cached": cached_current and (cached_upcoming or bool(synced_fixtures)),
        "stale": stale,
        "quota_exceeded": quota_exceeded,
        "cooldown_active": cooldown_active,
        "provider_available": not quota_exceeded and not cooldown_active,
        "upcoming_available": upcoming_available,
        "timezone": "Asia/Kolkata",
        "sync": sync_meta,
        "message": notice_message,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


async def fetch_external_match_detail(external_id: str) -> dict[str, Any]:
    settings = get_settings()
    if not _is_key_configured(settings.cricket_api_key):
        return {
            "configured": False,
            "provider": settings.cricket_api_provider,
            "match": None,
            "scorecard": [],
            "scorecard_available": False,
            "message": "CRICKET_API_KEY is not configured.",
        }

    safe_id = (external_id or "").strip()
    if not safe_id:
        return {
            "configured": True,
            "provider": settings.cricket_api_provider,
            "match": None,
            "scorecard": [],
            "scorecard_available": False,
            "cached": False,
            "message": "External match ID is required.",
        }

    cache_key = f"cricapi:scorecard:{safe_id}"
    cached_payload = cricket_cache.get(cache_key)
    if cached_payload is not None:
        return {**cached_payload, "cached": True}

    base = settings.cricket_api_base_url.rstrip("/")
    try:
        _check_quota_breaker(estimated_hits=SCORECARD_ESTIMATED_HITS)
        data = await _coalesce(
            cache_key,
            lambda: _get_json_with_retry(
                f"{base}/match_scorecard",
                {"apikey": settings.cricket_api_key, "id": safe_id},
            ),
        )
    except QuotaExceededError as exc:
        stale_payload = cricket_cache.get_stale(cache_key)
        if stale_payload is not None:
            return {
                **stale_payload,
                "cached": True,
                "stale": True,
                "quota_exceeded": True,
                "message": f"{exc} Showing last cached scorecard.",
            }
        cached_list = cricket_cache.get_stale("cricapi:currentMatches") or []
        fallback_match = next(
            (m for m in cached_list if isinstance(m, dict) and str(m.get("id") or "").strip() == safe_id),
            None,
        )
        if fallback_match is not None:
            return {
                "configured": True,
                "provider": settings.cricket_api_provider,
                "match": fallback_match,
                "scorecard": [],
                "scorecard_available": False,
                "cached": True,
                "stale": True,
                "quota_exceeded": True,
                "message": f"{exc} Showing cached match summary without detailed scorecard.",
            }
        raise
    except RuntimeError as exc:
        err_lower = str(exc).lower()
        is_scorecard_missing = "scorecard" in err_lower and (
            "not found" in err_lower
            or "not available" in err_lower
            or "no scorecard" in err_lower
        )
        if is_scorecard_missing:
            cached_list = cricket_cache.get_stale("cricapi:currentMatches") or []
            fallback_match = next(
                (m for m in cached_list if isinstance(m, dict) and str(m.get("id") or "").strip() == safe_id),
                None,
            )
            if fallback_match is not None:
                payload = {
                    "configured": True,
                    "provider": settings.cricket_api_provider,
                    "match": fallback_match,
                    "scorecard": [],
                    "scorecard_available": False,
                    "cached": False,
                    "message": (
                        "Detailed scorecard is not published by CricketData.org for this match yet. "
                        "Showing cached match summary."
                    ),
                }
                # Cache negative scorecard lookup so refreshes do not burn 10 quota hits each time.
                ttl = COMPLETED_SCORECARD_TTL_SECONDS if fallback_match.get("status") == "completed" else max(settings.cricket_cache_ttl_seconds, MATCH_LIST_MIN_TTL_SECONDS)
                cricket_cache.set(cache_key, payload, ttl)
                return payload
            return {
                "configured": True,
                "provider": settings.cricket_api_provider,
                "match": None,
                "scorecard": [],
                "scorecard_available": False,
                "cached": False,
                "message": f"Scorecard for match '{safe_id}' was not found at provider.",
            }
        raise

    raw = data.get("data") if isinstance(data.get("data"), dict) else None
    if raw is None:
        return {
            "configured": True,
            "provider": settings.cricket_api_provider,
            "match": None,
            "scorecard": [],
            "scorecard_available": False,
            "cached": False,
            "message": f"Match '{safe_id}' not found at provider.",
        }

    norm_match = _normalize_cricapi_match(raw, fallback_id=safe_id)
    scorecard, scorecard_available = _normalize_scorecard_innings(raw.get("scorecard"))
    payload = {
        "configured": True,
        "provider": settings.cricket_api_provider,
        "match": norm_match,
        "scorecard": scorecard,
        "scorecard_available": scorecard_available,
        "cached": False,
        "message": None
        if scorecard_available
        else "Detailed scorecard is not published by CricketData.org for this match yet.",
    }
    ttl = COMPLETED_SCORECARD_TTL_SECONDS if norm_match.get("status") == "completed" else max(settings.cricket_cache_ttl_seconds, MATCH_LIST_MIN_TTL_SECONDS)
    cricket_cache.set(cache_key, payload, ttl)
    return payload


async def fetch_cricket_news(query: str = "cricket", page_size: int = 12) -> dict[str, Any]:
    settings = get_settings()
    if not _is_key_configured(settings.news_api_key):
        return {
            "configured": False,
            "articles": [],
            "total": 0,
            "cached": False,
            "message": (
                "Cricket news API key is not configured yet. Add NEWS_API_KEY "
                "to .env to load authorized cricket news articles."
            ),
        }

    safe_q = (query or "cricket").strip()[:80]
    safe_size = max(1, min(30, page_size))
    cache_key = f"news:{safe_q}:{safe_size}"
    cached_articles = cricket_cache.get(cache_key)
    if cached_articles is not None:
        return {
            "configured": True,
            "articles": cached_articles,
            "total": len(cached_articles),
            "cached": True,
        }

    base = settings.news_api_base_url.rstrip("/")
    data = await _get_json_with_retry(
        f"{base}/everything",
        {
            "q": safe_q,
            "language": "en",
            "sortBy": "publishedAt",
            "pageSize": safe_size,
            "apiKey": settings.news_api_key,
        },
    )
    items = data.get("articles") if isinstance(data.get("articles"), list) else []
    articles = [
        {
            "title": str(a.get("title") or ""),
            "description": str(a.get("description") or "") or None,
            "source": str((a.get("source") or {}).get("name") or "News"),
            "url": str(a.get("url") or ""),
            "image_url": str(a.get("urlToImage") or "") or None,
            "published_at": str(a.get("publishedAt") or "") or None,
        }
        for a in items
        if isinstance(a, dict) and a.get("title") and a.get("url")
    ]
    cricket_cache.set(cache_key, articles, settings.news_cache_ttl_seconds)
    return {
        "configured": True,
        "articles": articles,
        "total": len(articles),
        "cached": False,
    }


FORMAT_SORT_ORDER = {"test": 0, "odi": 1, "t20i": 2, "t20": 3, "ipl": 4}


def _sort_formats(formats: list[str] | set[str]) -> list[str]:
    return sorted(formats, key=lambda f: (FORMAT_SORT_ORDER.get(f, 99), f))


def _group_player_stats(raw_stats: list[Any]) -> dict[str, dict[str, dict[str, str]]]:
    """Group CricAPI players_info stats[] into {format: {batting: {...}, bowling: {...}}}."""
    grouped: dict[str, dict[str, dict[str, str]]] = {}
    for entry in raw_stats:
        if not isinstance(entry, dict):
            continue
        fn = str(entry.get("fn") or "").strip().lower()
        fmt = str(entry.get("matchtype") or "").strip().lower()
        stat_key = str(entry.get("stat") or "").strip().lower()
        val = str(entry.get("value") or "").strip()
        if fn not in ("batting", "bowling") or not fmt or not stat_key:
            continue
        fmt_bucket = grouped.setdefault(fmt, {"batting": {}, "bowling": {}})
        fmt_bucket[fn][stat_key] = val
    return grouped


async def search_external_players(query: str) -> dict[str, Any]:
    """Search real players via CricketData.org /players (1 hit per uncached query)."""
    settings = get_settings()
    if not _is_key_configured(settings.cricket_api_key):
        return {
            "configured": False,
            "provider": settings.cricket_api_provider,
            "players": [],
            "total": 0,
            "cached": False,
            "message": "CRICKET_API_KEY is not configured.",
        }

    safe_q = (query or "").strip()[:80]
    if len(safe_q) < 2:
        return {
            "configured": True,
            "provider": settings.cricket_api_provider,
            "players": [],
            "total": 0,
            "cached": False,
            "message": "Enter at least 2 characters to search players.",
        }

    cache_key = f"cricapi:players_search:{safe_q.lower()}"
    cached_players = cricket_cache.get(cache_key)
    if cached_players is not None:
        return {
            "configured": True,
            "provider": settings.cricket_api_provider,
            "players": cached_players,
            "total": len(cached_players),
            "cached": True,
        }

    base = settings.cricket_api_base_url.rstrip("/")
    try:
        _check_quota_breaker()
        data = await _coalesce(
            cache_key,
            lambda: _get_json_with_retry(
                f"{base}/players",
                {"apikey": settings.cricket_api_key, "offset": 0, "search": safe_q},
            ),
        )
    except QuotaExceededError as exc:
        stale_players = cricket_cache.get_stale(cache_key)
        if stale_players is not None:
            return {
                "configured": True,
                "provider": settings.cricket_api_provider,
                "players": stale_players,
                "total": len(stale_players),
                "cached": True,
                "stale": True,
                "quota_exceeded": True,
                "message": f"{exc} Showing last cached search results.",
            }
        raise
    items = data.get("data") if isinstance(data.get("data"), list) else []
    seen: set[str] = set()
    players = []
    for p in items:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "").strip()
        name = str(p.get("name") or "").strip()
        if not pid or not name or pid in seen:
            continue
        seen.add(pid)
        players.append(
            {
                "id": pid,
                "name": name,
                "country": str(p.get("country") or "").strip() or None,
                "is_demo": False,
            }
        )

    cricket_cache.set(cache_key, players, PLAYER_SEARCH_CACHE_TTL_SECONDS)
    return {
        "configured": True,
        "provider": settings.cricket_api_provider,
        "players": players,
        "total": len(players),
        "cached": False,
    }


async def fetch_external_player_info(player_id: str) -> dict[str, Any]:
    """Fetch real player profile & format-wise stats via /players_info (1 hit, 1h cache)."""
    settings = get_settings()
    if not _is_key_configured(settings.cricket_api_key):
        return {
            "configured": False,
            "provider": settings.cricket_api_provider,
            "player": None,
            "stats": {},
            "recent_performances": [],
            "recent_available": False,
            "cached": False,
            "message": "CRICKET_API_KEY is not configured.",
        }

    safe_id = (player_id or "").strip()
    if not safe_id:
        return {
            "configured": True,
            "provider": settings.cricket_api_provider,
            "player": None,
            "stats": {},
            "recent_performances": [],
            "recent_available": False,
            "cached": False,
            "message": "Player ID is required.",
        }

    cache_key = f"cricapi:player_info:{safe_id}"
    cached_payload = cricket_cache.get(cache_key)
    if cached_payload is not None:
        return {**cached_payload, "cached": True}

    base = settings.cricket_api_base_url.rstrip("/")
    try:
        _check_quota_breaker()
        data = await _coalesce(
            cache_key,
            lambda: _get_json_with_retry(
                f"{base}/players_info",
                {"apikey": settings.cricket_api_key, "id": safe_id},
            ),
        )
    except QuotaExceededError as exc:
        stale_payload = cricket_cache.get_stale(cache_key)
        if stale_payload is not None:
            return {
                **stale_payload,
                "cached": True,
                "stale": True,
                "quota_exceeded": True,
                "message": f"{exc} Showing last cached player profile.",
            }
        raise
    except RuntimeError as exc:
        if "not found" in str(exc).lower():
            return {
                "configured": True,
                "provider": settings.cricket_api_provider,
                "player": None,
                "stats": {},
                "recent_performances": [],
                "recent_available": False,
                "cached": False,
                "message": f"Player '{safe_id}' not found at provider.",
            }
        raise

    raw = data.get("data") if isinstance(data.get("data"), dict) else None
    if raw is None:
        return {
            "configured": True,
            "provider": settings.cricket_api_provider,
            "player": None,
            "stats": {},
            "recent_performances": [],
            "recent_available": False,
            "cached": False,
            "message": f"Player '{safe_id}' not found at provider.",
        }

    stats_raw = raw.get("stats") if isinstance(raw.get("stats"), list) else []
    grouped_stats = _group_player_stats(stats_raw)

    player = {
        "id": str(raw.get("id") or safe_id),
        "name": str(raw.get("name") or ""),
        "country": str(raw.get("country") or "") or None,
        "role": str(raw.get("role") or "") or None,
        "batting_style": str(raw.get("battingStyle") or "") or None,
        "bowling_style": str(raw.get("bowlingStyle") or "") or None,
        "date_of_birth": str(raw.get("dateOfBirth") or "") or None,
        "place_of_birth": str(raw.get("placeOfBirth") or "") or None,
        "image_url": str(raw.get("playerImg") or "") or None,
        "is_demo": False,
    }
    payload = {
        "configured": True,
        "provider": settings.cricket_api_provider,
        "player": player,
        "stats": grouped_stats,
        "formats": _sort_formats(grouped_stats.keys()),
        "recent_performances": [],
        "recent_available": False,
        "recent_message": (
            "Recent match-by-match performances are not provided by the CricketData.org "
            "players_info endpoint."
        ),
        "cached": False,
    }
    cricket_cache.set(cache_key, payload, PLAYER_INFO_CACHE_TTL_SECONDS)
    return payload


async def fetch_external_match_squad(external_id: str) -> dict[str, Any]:
    """Fetch match squad / playing XI on demand via /match_squad (10 hits, 10m cache)."""
    settings = get_settings()
    if not _is_key_configured(settings.cricket_api_key):
        return {
            "configured": False,
            "provider": settings.cricket_api_provider,
            "squads": [],
            "available": False,
            "cached": False,
            "message": "CRICKET_API_KEY is not configured.",
        }

    safe_id = (external_id or "").strip()
    cache_key = f"cricapi:match_squad:{safe_id}"
    cached_payload = cricket_cache.get(cache_key)
    if cached_payload is not None:
        return {**cached_payload, "cached": True}

    base = settings.cricket_api_base_url.rstrip("/")
    try:
        _check_quota_breaker(estimated_hits=SQUAD_ESTIMATED_HITS)
        data = await _coalesce(
            cache_key,
            lambda: _get_json_with_retry(
                f"{base}/match_squad",
                {"apikey": settings.cricket_api_key, "id": safe_id},
            ),
        )
    except QuotaExceededError as exc:
        stale_squad = cricket_cache.get_stale(cache_key)
        if stale_squad is not None:
            return {
                **stale_squad,
                "cached": True,
                "stale": True,
                "quota_exceeded": True,
                "message": f"{exc} Showing last cached squad.",
            }
        raise
    except RuntimeError as exc:
        if "not found" in str(exc).lower():
            payload = {
                "configured": True,
                "provider": settings.cricket_api_provider,
                "squads": [],
                "available": False,
                "cached": False,
                "message": "Playing XI / squad is not published by CricketData.org for this match.",
            }
            cricket_cache.set(cache_key, payload, MATCH_SQUAD_CACHE_TTL_SECONDS)
            return payload
        raise

    raw_teams = data.get("data") if isinstance(data.get("data"), list) else []
    squads = []
    for team in raw_teams:
        if not isinstance(team, dict):
            continue
        raw_players = team.get("players") if isinstance(team.get("players"), list) else []
        seen_pids: set[str] = set()
        players = []
        for p in raw_players:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or "").strip()
            pname = str(p.get("name") or "").strip()
            if not pname or (pid and pid in seen_pids):
                continue
            if pid:
                seen_pids.add(pid)
            players.append(
                {
                    "id": pid or None,
                    "name": pname,
                    "role": str(p.get("role") or "") or None,
                    "batting_style": str(p.get("battingStyle") or "") or None,
                    "bowling_style": str(p.get("bowlingStyle") or "") or None,
                    "country": str(p.get("country") or "") or None,
                    "image_url": str(p.get("playerImg") or "") or None,
                }
            )
        squads.append(
            {
                "team_name": str(team.get("teamName") or "Team"),
                "short_name": str(team.get("shortname") or "") or None,
                "img": str(team.get("img") or "") or None,
                "players": players,
            }
        )

    available = any(len(s["players"]) > 0 for s in squads)
    payload = {
        "configured": True,
        "provider": settings.cricket_api_provider,
        "squads": squads,
        "available": available,
        "cached": False,
        "message": None
        if available
        else "Playing XI / squad is not published by CricketData.org for this match.",
    }
    cricket_cache.set(cache_key, payload, MATCH_SQUAD_CACHE_TTL_SECONDS)
    return payload
