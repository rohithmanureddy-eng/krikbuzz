"""Sliding-window rate limiter for fan chat (5 messages / 10s per user).

Uses Redis sorted sets when Redis is reachable for multi-instance enforcement,
with a thread-safe in-memory fallback for local single-instance deployments.
"""

from __future__ import annotations

import logging
import math
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass

from app.services.websocket_manager import ws_manager

logger = logging.getLogger("krikbuzz.ratelimit")

CHAT_RATE_LIMIT = 5
CHAT_WINDOW_SECONDS = 10.0


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class SlidingWindowRateLimiter:
    """Thread-safe per-user sliding-window rate limiter with optional Redis backing."""

    def __init__(
        self,
        max_requests: int = CHAT_RATE_LIMIT,
        window_seconds: float = CHAT_WINDOW_SECONDS,
    ) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def reset(self) -> None:
        """Clear in-memory counters (useful for isolated tests)."""
        with self._lock:
            self._buckets.clear()

    def _check_memory(self, key: str, now: float) -> RateLimitResult:
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                oldest = bucket[0]
                retry_after = max(1, math.ceil((oldest + self.window_seconds) - now))
                return RateLimitResult(
                    allowed=False,
                    limit=self.max_requests,
                    remaining=0,
                    retry_after_seconds=retry_after,
                )

            bucket.append(now)
            remaining = max(0, self.max_requests - len(bucket))
            return RateLimitResult(
                allowed=True,
                limit=self.max_requests,
                remaining=remaining,
                retry_after_seconds=0,
            )

    async def check_and_consume(self, key: str) -> RateLimitResult:
        """Atomically record a request if under the limit; otherwise return retry info."""
        now = time.time()
        redis_client = ws_manager._redis if ws_manager.redis_active else None  # noqa: SLF001

        if redis_client is not None:
            redis_key = f"krikbuzz:rl:{key}"
            cutoff = now - self.window_seconds
            member = f"{now:.6f}:{uuid.uuid4().hex}"
            try:
                pipe = redis_client.pipeline(transaction=True)
                pipe.zremrangebyscore(redis_key, 0, cutoff)
                pipe.zcard(redis_key)
                pipe.zrange(redis_key, 0, 0, withscores=True)
                _, current_count, oldest_entries = await pipe.execute()

                if int(current_count) >= self.max_requests:
                    oldest_score = float(oldest_entries[0][1]) if oldest_entries else now
                    retry_after = max(
                        1, math.ceil((oldest_score + self.window_seconds) - now)
                    )
                    return RateLimitResult(
                        allowed=False,
                        limit=self.max_requests,
                        remaining=0,
                        retry_after_seconds=retry_after,
                    )

                write_pipe = redis_client.pipeline(transaction=True)
                write_pipe.zadd(redis_key, {member: now})
                write_pipe.expire(redis_key, int(math.ceil(self.window_seconds)) + 1)
                await write_pipe.execute()

                return RateLimitResult(
                    allowed=True,
                    limit=self.max_requests,
                    remaining=max(0, self.max_requests - (int(current_count) + 1)),
                    retry_after_seconds=0,
                )
            except Exception as exc:
                logger.warning(
                    "Redis rate limiter unavailable (%s); falling back to in-memory limiter.",
                    exc,
                )

        return self._check_memory(key, now)


chat_rate_limiter = SlidingWindowRateLimiter(
    max_requests=CHAT_RATE_LIMIT,
    window_seconds=CHAT_WINDOW_SECONDS,
)
