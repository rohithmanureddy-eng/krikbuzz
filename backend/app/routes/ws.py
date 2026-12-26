"""WebSocket real-time endpoint: /ws?matchId={id}&since={seq}."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.ball import Ball
from app.models.match import Match
from app.services.websocket_manager import serialize_ball_event, ws_manager

router = APIRouter(tags=["WebSocket"])
logger = logging.getLogger("krikbuzz.ws.route")


def _load_match_and_replay(
    match_id: str, since: int, session_factory=None
) -> tuple[bool, list[dict]]:
    factory = session_factory or SessionLocal
    with factory() as db:  # type: Session
        if db.get(Match, match_id) is None:
            return False, []
        balls = db.scalars(
            select(Ball)
            .where(Ball.match_id == match_id, Ball.seq > since)
            .order_by(Ball.seq.asc())
        ).all()
        return True, [serialize_ball_event(b) for b in balls]


@router.websocket("/ws")
async def match_websocket(
    websocket: WebSocket,
    match_id: str = Query(alias="matchId", min_length=1, max_length=64),
    since: int = Query(default=0, ge=0),
) -> None:
    """Stream ball-by-ball and match events with race-safe sequence replay."""
    await websocket.accept()

    # Subscribe in buffering mode BEFORE reading DB so zero live balls are missed.
    sub = await ws_manager.register_buffering(websocket, match_id, since=since)
    try:
        exists, replay_events = _load_match_and_replay(
            match_id,
            since,
            session_factory=getattr(websocket.app.state, "ws_session_factory", None),
        )
        if not exists:
            await websocket.send_json(
                {"type": "error", "detail": f"Match '{match_id}' not found."}
            )
            await websocket.close(code=1008)
            return

        ready = await ws_manager.finish_replay(sub, replay_events)
        if not ready:
            return

        # Keep connection open; handle lightweight client keepalive pings.
        while True:
            raw = await websocket.receive_text()
            if raw.strip().lower() == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        logger.debug("WebSocket disconnected for match '%s'.", match_id)
    except Exception as exc:
        logger.debug("WebSocket closed with error for match '%s': %s", match_id, exc)
    finally:
        await ws_manager.disconnect(sub)
