"""WebSocket connection manager with race-safe replay, dedup, and Redis Pub/Sub."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket
from redis.asyncio import Redis

from app.config import get_settings
from app.models.ball import Ball

logger = logging.getLogger("krikbuzz.ws")

CHANNEL_PREFIX = "krikbuzz:match:"


def serialize_ball_event(ball: Ball) -> dict[str, Any]:
    """Convert a persisted Ball ORM object into the required WebSocket JSON event."""
    return {
        "type": "ball",
        "seq": ball.seq,
        "match_id": ball.match_id,
        "innings": ball.innings,
        "over_number": ball.over_number,
        "ball_number": ball.ball_number,
        "batter": ball.batter,
        "bowler": ball.bowler,
        "runs_batter": ball.runs_batter,
        "extras": ball.extras,
        "total_runs": ball.total_runs,
        "extra_type": ball.extra_type,
        "is_wicket": ball.is_wicket,
        "wicket_type": ball.wicket_type,
        "is_legal": ball.is_legal,
        "commentary": ball.commentary,
        "created_at": ball.created_at.isoformat() if ball.created_at else None,
    }


@dataclass(eq=False)
class ClientSubscription:
    """Tracks per-connection replay buffering and sequence deduplication state."""

    websocket: WebSocket
    match_id: str
    last_sent_seq: int = 0
    buffering: bool = True
    buffer: list[dict[str, Any]] = field(default_factory=list)
    seen_event_ids: set[str] = field(default_factory=set)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send_event(self, event: dict[str, Any]) -> bool:
        """Send an event in-order with deduplication. Returns False if socket died."""
        event_type = event.get("type")
        event_id = event.get("_event_id")

        if event_type == "ball":
            seq = int(event.get("seq", 0))
            if seq <= self.last_sent_seq:
                return True
        elif event_id and event_id in self.seen_event_ids:
            return True

        clean_payload = {k: v for k, v in event.items() if not k.startswith("_")}
        async with self.send_lock:
            try:
                await self.websocket.send_json(clean_payload)
            except Exception:
                return False

            if event_type == "ball":
                seq = int(event.get("seq", 0))
                if seq > self.last_sent_seq:
                    self.last_sent_seq = seq
            elif event_id:
                self.seen_event_ids.add(event_id)
                if len(self.seen_event_ids) > 512:
                    self.seen_event_ids.clear()
        return True


class WebSocketManager:
    """Manages match-scoped WebSocket rooms, race-safe replay, and Redis Pub/Sub."""

    def __init__(self) -> None:
        self._rooms: dict[str, set[ClientSubscription]] = {}
        self._lock = asyncio.Lock()
        self._redis: Redis | None = None
        self._pubsub_task: asyncio.Task[None] | None = None
        self._redis_available = False
        self.instance_id = uuid.uuid4().hex

    @property
    def redis_active(self) -> bool:
        return self._redis_available

    async def start_redis(self) -> None:
        """Connect to Redis Pub/Sub if enabled and reachable; fallback gracefully otherwise."""
        settings = get_settings()
        if not settings.redis_enabled:
            logger.info("Redis Pub/Sub disabled via config; using local WebSocket fan-out.")
            return

        try:
            client = Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
            )
            await client.ping()
            self._redis = client
            self._redis_available = True
            self._pubsub_task = asyncio.create_task(
                self._redis_listener(client),
                name="krikbuzz-redis-pubsub",
            )
            logger.info("Redis Pub/Sub connected at %s.", settings.redis_url)
        except Exception as exc:
            self._redis = None
            self._redis_available = False
            logger.warning(
                "Redis Pub/Sub unavailable (%s); falling back to single-instance fan-out.",
                exc,
            )

    async def stop_redis(self) -> None:
        """Cleanly cancel Redis subscriber task and close connection."""
        if self._pubsub_task is not None:
            self._pubsub_task.cancel()
            try:
                await self._pubsub_task
            except asyncio.CancelledError:
                pass
            self._pubsub_task = None

        if self._redis is not None:
            try:
                await self._redis.aclose()
            except Exception:
                pass
            self._redis = None
        self._redis_available = False

    async def _redis_listener(self, client: Redis) -> None:
        pubsub = client.pubsub()
        try:
            await pubsub.psubscribe(f"{CHANNEL_PREFIX}*")
            async for message in pubsub.listen():
                if message.get("type") != "pmessage":
                    continue
                channel = str(message.get("channel", ""))
                if not channel.startswith(CHANNEL_PREFIX):
                    continue
                match_id = channel[len(CHANNEL_PREFIX) :]
                raw = message.get("data")
                if not isinstance(raw, str):
                    continue
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                await self._fanout_local(match_id, event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Redis listener stopped (%s); reverting to local fan-out.", exc)
            self._redis_available = False
        finally:
            try:
                await pubsub.punsubscribe(f"{CHANNEL_PREFIX}*")
                await pubsub.aclose()
            except Exception:
                pass

    async def register_buffering(
        self, websocket: WebSocket, match_id: str, since: int = 0
    ) -> ClientSubscription:
        """Register a socket in buffering mode BEFORE reading DB history (race-safe)."""
        sub = ClientSubscription(
            websocket=websocket,
            match_id=match_id,
            last_sent_seq=max(0, since),
            buffering=True,
        )
        async with self._lock:
            self._rooms.setdefault(match_id, set()).add(sub)
        return sub

    async def finish_replay(
        self, sub: ClientSubscription, replay_events: list[dict[str, Any]]
    ) -> bool:
        """Send persisted replay balls first, then flush buffered live events in seq order."""
        # 1. Replay DB history strictly in ascending seq order.
        ordered_replay = sorted(replay_events, key=lambda e: int(e.get("seq", 0)))
        for event in ordered_replay:
            if not await sub.send_event(event):
                await self.disconnect(sub)
                return False

        # 2. Drain events buffered during replay without gaps or duplicates.
        while True:
            async with self._lock:
                if not sub.buffer:
                    sub.buffering = False
                    break
                pending = sub.buffer
                sub.buffer = []

            ball_events = sorted(
                [e for e in pending if e.get("type") == "ball"],
                key=lambda e: int(e.get("seq", 0)),
            )
            other_events = [e for e in pending if e.get("type") != "ball"]

            for event in ball_events + other_events:
                if not await sub.send_event(event):
                    await self.disconnect(sub)
                    return False

        return True

    async def disconnect(self, sub: ClientSubscription) -> None:
        async with self._lock:
            room = self._rooms.get(sub.match_id)
            if room is not None:
                room.discard(sub)
                if not room:
                    del self._rooms[sub.match_id]

    async def active_connections(self, match_id: str) -> int:
        async with self._lock:
            return len(self._rooms.get(match_id, ()))

    async def publish_event(self, match_id: str, event: dict[str, Any]) -> None:
        """Publish an event to Redis Pub/Sub (if active) or directly to local room."""
        envelope = dict(event)
        envelope.setdefault("_event_id", uuid.uuid4().hex)

        if self._redis_available and self._redis is not None:
            try:
                await self._redis.publish(
                    f"{CHANNEL_PREFIX}{match_id}", json.dumps(envelope)
                )
                return
            except Exception as exc:
                logger.warning("Redis publish failed (%s); falling back to local fan-out.", exc)
                self._redis_available = False

        await self._fanout_local(match_id, envelope)

    async def broadcast_ball(self, ball: Ball) -> None:
        """Convenience hook wired to SimulatorManager.register_on_ball."""
        await self.publish_event(ball.match_id, serialize_ball_event(ball))

    async def _fanout_local(self, match_id: str, event: dict[str, Any]) -> None:
        dead: list[ClientSubscription] = []
        to_send: list[ClientSubscription] = []

        async with self._lock:
            room = list(self._rooms.get(match_id, ()))
            for sub in room:
                if sub.buffering:
                    sub.buffer.append(event)
                else:
                    to_send.append(sub)

        if to_send:
            results = await asyncio.gather(
                *(sub.send_event(event) for sub in to_send),
                return_exceptions=True,
            )
            for sub, ok in zip(to_send, results):
                if ok is not True:
                    dead.append(sub)

        for sub in dead:
            await self.disconnect(sub)


ws_manager = WebSocketManager()
