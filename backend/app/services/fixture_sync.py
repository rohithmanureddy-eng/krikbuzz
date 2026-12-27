"""Quota-aware rolling cricket fixture discovery and synchronization service.

Uses Redis for:
- Distributed locking across backend workers (SET NX EX + Lua compare-and-delete).
- Persistent series catalog and rolling pagination cursor.
- Per-series fixture lists (12h TTL, 7-day stale retention).
- Merged, deduplicated fixture index.
- Operational sync metadata and honest partial-coverage reporting.

Never modifies PostgreSQL schema, never hardcodes individual matches/teams/series IDs,
and strictly enforces the daily API reserve for background synchronization.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import get_settings

logger = logging.getLogger("krikbuzz.fixture_sync")

REDIS_SYNC_LOCK_KEY = "krikbuzz:cricket:sync:lock"
REDIS_SYNC_CATALOG_KEY = "krikbuzz:cricket:sync:series_catalog"
REDIS_SYNC_FIXTURES_KEY = "krikbuzz:cricket:sync:fixtures_index"
REDIS_SYNC_SERIES_PREFIX = "krikbuzz:cricket:sync:series_fixtures:"
REDIS_SYNC_META_KEY = "krikbuzz:cricket:sync:meta"
STALE_FIXTURE_TTL_SECONDS = 7 * 86400

_RELEASE_LOCK_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
else
    return 0
end
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(ts: str | None) -> float:
    if not ts:
        return 0.0
    try:
        iso = ts[:-1] + "+00:00" if ts.endswith("Z") else ts
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


def _is_iso_date(val: str) -> bool:
    return len(val) >= 10 and bool(re.match(r"^\d{4}-\d{2}-\d{2}$", val[:10]))


class FixtureSyncManager:
    """Manages distributed-locked, quota-budgeted rolling cricket fixture sync."""

    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._stopping = False
        self._local_lock = asyncio.Lock()
        self._catalog: dict[str, dict[str, Any]] = {}
        self._catalog_offset: int = 0
        self._catalog_total_rows: int = 0
        self._catalog_updated_at: str | None = None
        self._fixtures: dict[str, dict[str, Any]] = {}
        self._meta: dict[str, Any] = {
            "last_sync_at": None,
            "last_success_at": None,
            "sync_paused_reason": None,
            "last_error": None,
        }

    def clear_local_state(self) -> None:
        """Reset in-memory mirror state (used in unit tests)."""
        self._catalog = {}
        self._catalog_offset = 0
        self._catalog_total_rows = 0
        self._catalog_updated_at = None
        self._fixtures = {}
        self._meta = {
            "last_sync_at": None,
            "last_success_at": None,
            "sync_paused_reason": None,
            "last_error": None,
        }

    # --- Distributed Lock ---
    def _acquire_distributed_lock(self, ttl_seconds: int) -> str | None:
        from app.services.cricket_provider import cricket_cache

        token = uuid.uuid4().hex
        r = cricket_cache._get_redis()
        if r is None:
            # Single-process fallback guarded by asyncio.Lock
            return token
        try:
            acquired = r.set(REDIS_SYNC_LOCK_KEY, token, nx=True, ex=max(30, int(ttl_seconds)))
            return token if acquired else None
        except Exception as exc:
            cricket_cache._drop_redis(exc)
            return None

    def _release_distributed_lock(self, token: str) -> None:
        from app.services.cricket_provider import cricket_cache

        r = cricket_cache._get_redis()
        if r is None:
            return
        try:
            r.eval(_RELEASE_LOCK_LUA, 1, REDIS_SYNC_LOCK_KEY, token)
        except Exception:
            try:
                if r.get(REDIS_SYNC_LOCK_KEY) == token:
                    r.delete(REDIS_SYNC_LOCK_KEY)
            except Exception as exc:
                cricket_cache._drop_redis(exc)

    # --- Persistence helpers (Redis with in-memory mirror) ---
    def _load_state(self) -> None:
        from app.services.cricket_provider import cricket_cache

        r = cricket_cache._get_redis()
        if r is None:
            return
        try:
            raw_cat = r.get(REDIS_SYNC_CATALOG_KEY)
            if raw_cat:
                parsed = json.loads(raw_cat)
                if isinstance(parsed, dict):
                    self._catalog = parsed.get("series") if isinstance(parsed.get("series"), dict) else {}
                    self._catalog_offset = int(parsed.get("offset") or 0)
                    self._catalog_total_rows = int(parsed.get("total_rows") or 0)
                    self._catalog_updated_at = parsed.get("updated_at")

            raw_fix = r.get(REDIS_SYNC_FIXTURES_KEY)
            if raw_fix:
                parsed_fix = json.loads(raw_fix)
                if isinstance(parsed_fix, dict):
                    self._fixtures = parsed_fix

            raw_meta = r.get(REDIS_SYNC_META_KEY)
            if raw_meta:
                parsed_meta = json.loads(raw_meta)
                if isinstance(parsed_meta, dict):
                    self._meta.update(parsed_meta)
        except Exception as exc:
            cricket_cache._drop_redis(exc)

    def _save_state(self) -> None:
        from app.services.cricket_provider import cricket_cache

        r = cricket_cache._get_redis()
        if r is None:
            return
        try:
            pipe = r.pipeline()
            pipe.set(
                REDIS_SYNC_CATALOG_KEY,
                json.dumps(
                    {
                        "series": self._catalog,
                        "offset": self._catalog_offset,
                        "total_rows": self._catalog_total_rows,
                        "updated_at": self._catalog_updated_at,
                    }
                ),
                ex=STALE_FIXTURE_TTL_SECONDS,
            )
            pipe.set(
                REDIS_SYNC_FIXTURES_KEY,
                json.dumps(self._fixtures),
                ex=STALE_FIXTURE_TTL_SECONDS,
            )
            pipe.set(
                REDIS_SYNC_META_KEY,
                json.dumps(self._meta),
                ex=STALE_FIXTURE_TTL_SECONDS,
            )
            pipe.execute()
        except Exception as exc:
            cricket_cache._drop_redis(exc)

    def _save_series_fixtures(self, series_id: str, fixtures: list[dict[str, Any]], ttl_seconds: int) -> None:
        from app.services.cricket_provider import cricket_cache

        r = cricket_cache._get_redis()
        if r is None:
            return
        try:
            r.set(
                REDIS_SYNC_SERIES_PREFIX + series_id,
                json.dumps(fixtures),
                ex=max(STALE_FIXTURE_TTL_SECONDS, ttl_seconds),
            )
        except Exception as exc:
            cricket_cache._drop_redis(exc)

    # --- Public read APIs (zero upstream calls) ---
    def get_synced_fixtures(self) -> list[dict[str, Any]]:
        self._load_state()
        return list(self._fixtures.values())

    def get_sync_status(self) -> dict[str, Any]:
        from app.services.cricket_provider import (
            _classify_scope,
            _is_key_configured,
            get_cooldown_status,
            get_quota_status,
        )

        settings = get_settings()
        self._load_state()
        ttl = settings.cricket_series_info_ttl_seconds
        now_ts = time.time()

        series_total = len(self._catalog)
        synced = 0
        pending = 0
        for s in self._catalog.values():
            last_ts = _parse_iso(s.get("last_synced_at"))
            if last_ts > 0 and (now_ts - last_ts) < ttl:
                synced += 1
            else:
                pending += 1

        coverage_by_scope: dict[str, int] = {
            "international": 0,
            "domestic": 0,
            "franchise": 0,
            "unknown": 0,
        }
        for m in self._fixtures.values():
            sc = _classify_scope(str(m.get("name") or ""), str(m.get("series") or ""))
            coverage_by_scope[sc] = coverage_by_scope.get(sc, 0) + 1

        quota = get_quota_status()
        cooldown = get_cooldown_status()
        configured = _is_key_configured(settings.cricket_api_key)
        provider_available = not quota.get("quota_exceeded") and not cooldown.get("cooldown_active")
        ok_budget, _budget_reason = self._has_sync_budget()
        raw_paused_reason = self._meta.get("sync_paused_reason")

        if not settings.cricket_sync_enabled:
            sync_state = "disabled"
        elif not configured:
            sync_state = "unconfigured"
        elif cooldown.get("cooldown_active"):
            sync_state = "cooldown"
        elif quota.get("quota_exceeded"):
            sync_state = "quota_exceeded"
        elif not ok_budget:
            sync_state = "reserve_paused"
        elif raw_paused_reason:
            # Previously paused, but neither cooldown nor quota nor reserve is blocking now.
            sync_state = "ready_to_resume"
        else:
            sync_state = "active"

        stale_pause_reason = bool(
            raw_paused_reason
            and provider_available
            and ok_budget
            and (
                "quota" in raw_paused_reason.lower()
                or "blocked" in raw_paused_reason.lower()
                or "cooldown" in raw_paused_reason.lower()
            )
        )

        catalog_complete = (
            self._catalog_total_rows > 0
            and self._catalog_offset >= self._catalog_total_rows
        )
        coverage_complete = series_total > 0 and pending == 0 and catalog_complete

        limitation_note: str | None = None
        if not coverage_complete:
            parts = []
            if pending > 0:
                parts.append(f"{pending} discovered series pending sync")
            if not catalog_complete:
                parts.append("series catalog discovery is rolling to stay within daily quota")
            if quota.get("hits_limit"):
                parts.append(
                    f"free-tier quota limit ({quota['hits_limit']} hits/day, "
                    f"{settings.cricket_daily_hit_reserve} reserved for user requests)"
                )
            limitation_note = (
                "Partial coverage: " + "; ".join(parts) + "."
                if parts
                else "Coverage is rolling and may be incomplete until the next sync cycle."
            )

        return {
            "enabled": bool(settings.cricket_sync_enabled),
            "sync_state": sync_state,
            "provider_available": provider_available,
            "can_resume": bool(settings.cricket_sync_enabled and configured and ok_budget),
            "cooldown_active": bool(cooldown.get("cooldown_active")),
            "cooldown_until": cooldown.get("cooldown_until"),
            "cooldown_remaining_seconds": cooldown.get("cooldown_remaining_seconds", 0),
            "cooldown_reason": cooldown.get("cooldown_reason"),
            "last_sync_at": self._meta.get("last_sync_at"),
            "last_success_at": self._meta.get("last_success_at"),
            "sync_paused_reason": raw_paused_reason,
            "stale_pause_reason": stale_pause_reason,
            "last_error": self._meta.get("last_error"),
            "series_discovered": series_total,
            "series_synced": synced,
            "series_pending": pending,
            "catalog_offset": self._catalog_offset,
            "catalog_total_rows": self._catalog_total_rows,
            "catalog_complete": catalog_complete,
            "fixtures_total": len(self._fixtures),
            "coverage_by_scope": coverage_by_scope,
            "coverage_complete": coverage_complete,
            "limitation_note": limitation_note,
            "batch_size": settings.cricket_sync_batch_size,
            "effective_batch_size": self._effective_batch_size(),
            "next_sync_interval_seconds": self._next_sleep_seconds(),
            "daily_hit_reserve": settings.cricket_daily_hit_reserve,
            "series_info_ttl_seconds": settings.cricket_series_info_ttl_seconds,
        }

    # --- Quota check & adaptive throttling ---
    def _has_sync_budget(self) -> tuple[bool, str | None]:
        from app.services.cricket_provider import get_cooldown_status, get_quota_status

        cd = get_cooldown_status()
        if cd.get("cooldown_active"):
            mins = max(1, (int(cd.get("cooldown_remaining_seconds") or 0) + 59) // 60)
            return (
                False,
                f"Provider temporary cooldown active ({cd.get('cooldown_reason') or 'blocked'}). "
                f"Paused for ~{mins} min.",
            )
        q = get_quota_status()
        if q.get("quota_exceeded"):
            return False, q.get("reason") or "Provider quota breaker is active."
        remaining = q.get("hits_remaining")
        reserve = q.get("sync_reserve_hits", 15)
        if isinstance(remaining, int) and remaining <= reserve:
            return (
                False,
                f"Background sync paused to preserve {reserve}-hit daily API reserve "
                f"({remaining} hits remaining).",
            )
        return True, None

    def _effective_batch_size(self) -> int:
        """Throttle series_info batch size automatically when remaining quota is low."""
        from app.services.cricket_provider import get_cooldown_status, get_quota_status

        settings = get_settings()
        if get_cooldown_status().get("cooldown_active"):
            return 0
        base_batch = max(1, int(settings.cricket_sync_batch_size))
        q = get_quota_status()
        if q.get("quota_exceeded"):
            return 0
        remaining = q.get("hits_remaining")
        reserve = int(q.get("sync_reserve_hits", settings.cricket_daily_hit_reserve))
        if not isinstance(remaining, int):
            return base_batch
        if remaining <= reserve:
            return 0
        if remaining <= reserve + 25:
            return 1
        return base_batch

    def _next_sleep_seconds(self) -> int:
        """Slow down background sync when quota is low; respect provider cooldown duration."""
        from app.services.cricket_provider import get_cooldown_status, get_quota_status

        settings = get_settings()
        base_interval = max(60, int(settings.cricket_sync_interval_seconds))
        cd = get_cooldown_status()
        if cd.get("cooldown_active"):
            rem = int(cd.get("cooldown_remaining_seconds") or 0)
            return min(3600, max(60, rem + 10))
        q = get_quota_status()
        if q.get("quota_exceeded"):
            return min(3600, max(base_interval, 1800))
        remaining = q.get("hits_remaining")
        reserve = int(q.get("sync_reserve_hits", settings.cricket_daily_hit_reserve))
        if isinstance(remaining, int):
            if remaining <= reserve:
                return min(3600, max(base_interval * 4, 1800))
            if remaining <= reserve + 25:
                return base_interval * 2
        return base_interval

    # --- Prioritization ---
    def _select_series_batch(self, batch_size: int, ttl_seconds: int, today_ist: str) -> list[dict[str, Any]]:
        now_ts = time.time()
        candidates: list[tuple[tuple[int, str, float], dict[str, Any]]] = []
        for s in self._catalog.values():
            last_ts = _parse_iso(s.get("last_synced_at"))
            is_stale = last_ts <= 0 or (now_ts - last_ts) >= ttl_seconds
            if not is_stale:
                continue
            start_date = str(s.get("start_date") or "")[:10]
            end_date = str(s.get("end_date") or "")[:10]
            is_active = bool(
                _is_iso_date(start_date)
                and start_date <= today_ist
                and (not _is_iso_date(end_date) or end_date >= today_ist)
            )
            priority = 0 if is_active else 1 if last_ts <= 0 else 2
            sort_date = start_date if _is_iso_date(start_date) else "9999-99-99"
            candidates.append(((priority, sort_date, last_ts), s))

        candidates.sort(key=lambda item: item[0])
        return [item[1] for item in candidates[: max(1, int(batch_size))]]

    # --- Core sync cycle ---
    async def run_sync_cycle(self, *, force_catalog: bool = False) -> dict[str, Any]:
        """Run one quota-safe, distributed-locked discovery & fixture sync cycle."""
        from app.services.cricket_provider import (
            IST,
            ProviderCooldownError,
            QuotaExceededError,
            _classify_scope,
            _get_json_with_retry,
            _is_key_configured,
            _normalize_cricapi_match,
        )

        settings = get_settings()
        if not _is_key_configured(settings.cricket_api_key):
            return {"ran": False, "reason": "CRICKET_API_KEY is not configured."}

        if self._local_lock.locked():
            return {"ran": False, "reason": "Sync already running in this worker."}

        async with self._local_lock:
            token = self._acquire_distributed_lock(settings.cricket_sync_lock_ttl_seconds)
            if token is None:
                return {"ran": False, "reason": "Another worker holds the sync lock."}

            try:
                self._load_state()
                self._meta["last_sync_at"] = _now_iso()
                self._meta["last_error"] = None

                ok, pause_reason = self._has_sync_budget()
                if not ok:
                    self._meta["sync_paused_reason"] = pause_reason
                    self._save_state()
                    return {"ran": False, "reason": pause_reason, "status": self.get_sync_status()}

                # Quota is available again — clear any previous pause reason so sync auto-resumes cleanly.
                self._meta["sync_paused_reason"] = None

                base = settings.cricket_api_base_url.rstrip("/")
                api_key = settings.cricket_api_key
                now_utc = datetime.now(timezone.utc)
                today_ist = now_utc.astimezone(IST).date().isoformat()
                hits_used_cycle = 0
                synced_series_ids: list[str] = []
                updated_fixtures = 0
                succeeded_this_cycle = False

                # Step 0: Refresh /currentMatches inside the single background sync loop
                # so dashboard visitors always hit Redis instead of burning upstream quota.
                from app.services.cricket_provider import (
                    MATCH_LIST_MIN_TTL_SECONDS,
                    _coalesce,
                    _fetch_all_current_matches,
                    cricket_cache,
                )

                if cricket_cache.get("cricapi:currentMatches") is None:
                    ok, pause_reason = self._has_sync_budget()
                    if ok:
                        try:
                            live_list = await _coalesce(
                                "cricapi:currentMatches",
                                lambda: _fetch_all_current_matches(base, api_key),
                            )
                            live_ttl = max(settings.cricket_cache_ttl_seconds, MATCH_LIST_MIN_TTL_SECONDS)
                            cricket_cache.set("cricapi:currentMatches", live_list, live_ttl)
                            hits_used_cycle += 1
                            succeeded_this_cycle = True
                            for m in live_list:
                                mid = m.get("id")
                                if mid:
                                    self._fixtures[mid] = m
                        except (QuotaExceededError, ProviderCooldownError) as exc:
                            if succeeded_this_cycle:
                                self._meta["last_success_at"] = _now_iso()
                            self._meta["sync_paused_reason"] = str(exc)
                            self._save_state()
                            return {"ran": True, "hits_used": hits_used_cycle, "paused": str(exc), "status": self.get_sync_status()}
                        except RuntimeError as exc:
                            self._meta["last_error"] = str(exc)
                    else:
                        self._meta["sync_paused_reason"] = pause_reason

                # Step 1: Rolling /series catalog discovery (1 page when due or empty)
                catalog_age = time.time() - _parse_iso(self._catalog_updated_at)
                need_catalog = (
                    force_catalog
                    or not self._catalog
                    or catalog_age >= settings.cricket_series_catalog_ttl_seconds
                )
                if need_catalog:
                    ok, pause_reason = self._has_sync_budget()
                    if ok:
                        try:
                            resp = await _get_json_with_retry(
                                f"{base}/series",
                                {"apikey": api_key, "offset": self._catalog_offset},
                            )
                            hits_used_cycle += 1
                            items = resp.get("data") if isinstance(resp.get("data"), list) else []
                            info = resp.get("info") if isinstance(resp.get("info"), dict) else {}
                            total_rows = info.get("totalRows")
                            if isinstance(total_rows, int) and total_rows > 0:
                                self._catalog_total_rows = total_rows

                            seen_name_date: set[str] = {
                                f"{s.get('name', '').lower()}|{str(s.get('start_date') or '')[:10]}"
                                for s in self._catalog.values()
                            }
                            for raw in items:
                                if not isinstance(raw, dict):
                                    continue
                                sid = str(raw.get("id") or "").strip()
                                sname = str(raw.get("name") or "").strip()
                                if not sid or not sname:
                                    continue
                                m_count = raw.get("matches")
                                if isinstance(m_count, int) and m_count <= 0:
                                    continue
                                start_d = str(raw.get("startDate") or "").strip()
                                end_d = str(raw.get("endDate") or "").strip()
                                dedup_key = f"{sname.lower()}|{start_d[:10]}"
                                if sid in self._catalog:
                                    continue
                                if dedup_key in seen_name_date:
                                    continue
                                seen_name_date.add(dedup_key)
                                self._catalog[sid] = {
                                    "id": sid,
                                    "name": sname,
                                    "start_date": start_d or None,
                                    "end_date": end_d or None,
                                    "matches": m_count if isinstance(m_count, int) else None,
                                    "scope": _classify_scope(sname, sname),
                                    "last_synced_at": None,
                                }

                            self._catalog_offset += len(items)
                            if (
                                not items
                                or (
                                    self._catalog_total_rows > 0
                                    and self._catalog_offset >= self._catalog_total_rows
                                )
                            ):
                                self._catalog_offset = 0
                            self._catalog_updated_at = _now_iso()
                            succeeded_this_cycle = True
                        except (QuotaExceededError, ProviderCooldownError) as exc:
                            if succeeded_this_cycle:
                                self._meta["last_success_at"] = _now_iso()
                            self._meta["sync_paused_reason"] = str(exc)
                            self._save_state()
                            return {"ran": True, "hits_used": hits_used_cycle, "paused": str(exc), "status": self.get_sync_status()}
                        except RuntimeError as exc:
                            self._meta["last_error"] = str(exc)
                    else:
                        self._meta["sync_paused_reason"] = pause_reason

                # Step 2: Rolling prioritized /series_info batch (throttled when quota is low)
                effective_batch = self._effective_batch_size()
                batch = (
                    self._select_series_batch(
                        effective_batch,
                        settings.cricket_series_info_ttl_seconds,
                        today_ist,
                    )
                    if effective_batch > 0
                    else []
                )
                for series_entry in batch:
                    ok, pause_reason = self._has_sync_budget()
                    if not ok:
                        self._meta["sync_paused_reason"] = pause_reason
                        break

                    sid = series_entry["id"]
                    sname = series_entry["name"]
                    try:
                        info_resp = await _get_json_with_retry(
                            f"{base}/series_info",
                            {"apikey": api_key, "id": sid},
                        )
                        hits_used_cycle += 1
                    except (QuotaExceededError, ProviderCooldownError) as exc:
                        self._meta["sync_paused_reason"] = str(exc)
                        break
                    except RuntimeError as exc:
                        self._meta["last_error"] = str(exc)
                        continue

                    info_data = info_resp.get("data") if isinstance(info_resp.get("data"), dict) else {}
                    info_meta = info_data.get("info") if isinstance(info_data.get("info"), dict) else {}
                    resolved_name = str(info_meta.get("name") or sname).strip()
                    match_list = info_data.get("matchList") if isinstance(info_data.get("matchList"), list) else []

                    per_series: list[dict[str, Any]] = []
                    for raw_m in match_list:
                        if not isinstance(raw_m, dict):
                            continue
                        norm = _normalize_cricapi_match(raw_m, default_series=resolved_name)
                        if not norm.get("series_id"):
                            norm["series_id"] = sid
                        mid = norm.get("id")
                        if not mid:
                            continue
                        self._fixtures[mid] = norm
                        per_series.append(norm)
                        updated_fixtures += 1

                    self._save_series_fixtures(sid, per_series, settings.cricket_series_info_ttl_seconds)
                    self._catalog[sid]["last_synced_at"] = _now_iso()
                    self._catalog[sid]["scope"] = _classify_scope(resolved_name, resolved_name)
                    synced_series_ids.append(sid)
                    succeeded_this_cycle = True

                if succeeded_this_cycle:
                    self._meta["last_success_at"] = _now_iso()
                elif not self._meta.get("sync_paused_reason"):
                    self._meta["sync_paused_reason"] = None

                self._save_state()
                return {
                    "ran": True,
                    "hits_used": hits_used_cycle,
                    "series_synced_now": synced_series_ids,
                    "fixtures_updated": updated_fixtures,
                    "status": self.get_sync_status(),
                }
            finally:
                self._release_distributed_lock(token)

    # --- Background scheduler ---
    async def _loop(self) -> None:
        # Delay slightly after startup so health checks settle immediately.
        await asyncio.sleep(5)
        while not self._stopping:
            try:
                await self.run_sync_cycle()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Background fixture sync error: %s", type(exc).__name__)
            try:
                sleep_s = self._next_sleep_seconds()
                await asyncio.sleep(sleep_s)
            except asyncio.CancelledError:
                break

    async def start(self) -> None:
        settings = get_settings()
        if not settings.cricket_sync_enabled:
            logger.info("Background cricket fixture sync is disabled.")
            return
        if self._task is not None and not self._task.done():
            return
        self._stopping = False
        self._task = asyncio.create_task(self._loop(), name="krikbuzz-fixture-sync")
        logger.info("Started background cricket fixture sync (interval=%ss).", settings.cricket_sync_interval_seconds)

    async def stop(self) -> None:
        self._stopping = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("Stopped background cricket fixture sync.")


fixture_sync_manager = FixtureSyncManager()
