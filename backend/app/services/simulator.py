"""Managed, persistent always-live cricket simulator for match 'demo'."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable

from sqlalchemy.orm import Session, sessionmaker

from app.db_init import ensure_demo_match
from app.models.ball import Ball
from app.models.match import Match
from app.services.ai_service import schedule_commentary_generation
from app.services.predictions import build_prediction_events_after_ball
from app.services.scoring import DeliveryInput, ensure_active_innings, record_delivery

logger = logging.getLogger("krikbuzz.simulator")

TEAM_LINEUPS: dict[str, list[str]] = {
    "India XI": [
        "R. Sharma",
        "V. Kohli",
        "S. Yadav",
        "R. Pant",
        "H. Pandya",
        "R. Jadeja",
    ],
    "Australia XI": [
        "T. Head",
        "M. Marsh",
        "S. Smith",
        "G. Maxwell",
        "M. Stoinis",
        "P. Cummins",
    ],
}

WICKET_TYPES = ("caught", "bowled", "lbw", "run_out")

OnBallCallback = Callable[[Ball], Awaitable[None]]
OnMatchEventCallback = Callable[[str, dict], Awaitable[None]]


def _deterministic_commentary(delivery: DeliveryInput) -> str:
    if delivery.is_wicket:
        kind = (delivery.wicket_type or "out").replace("_", " ")
        return f"WICKET! {delivery.batter} is {kind} off {delivery.bowler}."
    if delivery.extra_type == "wide":
        return f"Wide ball from {delivery.bowler}, {delivery.extras} extra run(s)."
    if delivery.extra_type == "no_ball":
        return f"No ball by {delivery.bowler}, {delivery.runs_batter + delivery.extras} run(s) added."
    if delivery.extra_type == "bye":
        return f"{delivery.extras} bye(s) taken."
    if delivery.extra_type == "leg_bye":
        return f"{delivery.extras} leg bye(s) taken."
    if delivery.runs_batter == 6:
        return f"SIX! {delivery.batter} launches {delivery.bowler} over the ropes."
    if delivery.runs_batter == 4:
        return f"FOUR! {delivery.batter} finds the boundary off {delivery.bowler}."
    if delivery.runs_batter == 0:
        return f"Dot ball. {delivery.bowler} keeps it tight to {delivery.batter}."
    return f"{delivery.batter} takes {delivery.runs_batter} run(s) off {delivery.bowler}."


def generate_random_delivery(
    batting_team: str,
    bowling_team: str,
    legal_balls_so_far: int,
    wickets_so_far: int,
    rng: random.Random | None = None,
) -> DeliveryInput:
    """Generate a realistic cricket delivery using existing team rosters."""
    gen = rng or random
    batters = TEAM_LINEUPS.get(batting_team, ["Batter 1", "Batter 2", "Batter 3", "Batter 4"])
    bowlers = TEAM_LINEUPS.get(bowling_team, ["Bowler 1", "Bowler 2", "Bowler 3", "Bowler 4"])

    # Rotate strike/batters based on wickets; rotate bowlers every over.
    batter_idx = min(wickets_so_far + (legal_balls_so_far % 2), len(batters) - 1)
    batter = batters[batter_idx]
    bowler = bowlers[(legal_balls_so_far // 6) % len(bowlers)]

    roll = gen.random()
    if roll < 0.055:
        delivery = DeliveryInput(
            batter=batter,
            bowler=bowler,
            runs_batter=0,
            extras=0,
            is_wicket=True,
            wicket_type=gen.choice(WICKET_TYPES),
        )
    elif roll < 0.09:
        delivery = DeliveryInput(
            batter=batter,
            bowler=bowler,
            runs_batter=0,
            extras=1,
            extra_type="wide",
        )
    elif roll < 0.115:
        extra_runs = gen.choice((0, 1, 4))
        delivery = DeliveryInput(
            batter=batter,
            bowler=bowler,
            runs_batter=extra_runs,
            extras=1,
            extra_type="no_ball",
        )
    elif roll < 0.14:
        delivery = DeliveryInput(
            batter=batter,
            bowler=bowler,
            runs_batter=0,
            extras=gen.choice((1, 2)),
            extra_type=gen.choice(("bye", "leg_bye")),
        )
    else:
        runs = gen.choices((0, 1, 2, 3, 4, 6), weights=(30, 34, 13, 3, 12, 8), k=1)[0]
        delivery = DeliveryInput(
            batter=batter,
            bowler=bowler,
            runs_batter=runs,
            extras=0,
        )

    return DeliveryInput(
        batter=delivery.batter,
        bowler=delivery.bowler,
        runs_batter=delivery.runs_batter,
        extras=delivery.extras,
        extra_type=delivery.extra_type,
        is_wicket=delivery.is_wicket,
        wicket_type=delivery.wicket_type,
        commentary=_deterministic_commentary(delivery),
    )


def simulate_one_delivery(
    db: Session,
    match_id: str,
    *,
    continuous_demo: bool | None = None,
) -> Ball:
    """Persist one simulated delivery atomically for the given match."""
    if match_id == "demo":
        match = ensure_demo_match(db)
    else:
        match = db.get(Match, match_id)
        if match is None:
            raise ValueError(f"Match '{match_id}' not found.")

    innings = ensure_active_innings(db, match)
    delivery = generate_random_delivery(
        batting_team=innings.batting_team,
        bowling_team=innings.bowling_team,
        legal_balls_so_far=innings.legal_balls,
        wickets_so_far=innings.wickets,
    )
    is_demo = continuous_demo if continuous_demo is not None else (match_id == "demo")

    ball = record_delivery(
        db,
        match_id,
        delivery,
        auto_advance_innings=True,
        continuous_demo=is_demo,
    )
    db.commit()
    db.refresh(ball)
    return ball


class SimulatorManager:
    """Manages at most one background simulation task per match ID."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._paused: set[str] = set()
        self._intervals: dict[str, float] = {}
        self._callbacks: list[OnBallCallback] = []
        self._event_callbacks: list[OnMatchEventCallback] = []
        self._lock = asyncio.Lock()

    def register_on_ball(self, callback: OnBallCallback) -> None:
        """Register an async listener notified after each ball is committed."""
        if callback not in self._callbacks:
            self._callbacks.append(callback)

    def register_on_event(self, callback: OnMatchEventCallback) -> None:
        """Register an async listener for secondary match events (over completed, leaderboard)."""
        if callback not in self._event_callbacks:
            self._event_callbacks.append(callback)

    def is_running(self, match_id: str) -> bool:
        task = self._tasks.get(match_id)
        return task is not None and not task.done()

    def is_paused(self, match_id: str) -> bool:
        return self.is_running(match_id) and match_id in self._paused

    def get_interval(self, match_id: str) -> float | None:
        return self._intervals.get(match_id)

    def get_state(self, match_id: str) -> str:
        if not self.is_running(match_id):
            return "stopped"
        if match_id in self._paused:
            return "paused"
        return "running"

    def pause(self, match_id: str) -> bool:
        """Pause simulation safely without cancelling task or losing match state."""
        if not self.is_running(match_id):
            return False
        self._paused.add(match_id)
        return True

    def resume(self, match_id: str) -> bool:
        """Resume a paused simulator from the exact persisted sequence."""
        if not self.is_running(match_id):
            return False
        self._paused.discard(match_id)
        return True

    async def start(
        self,
        match_id: str,
        session_factory: sessionmaker[Session],
        interval_seconds: float = 3.0,
    ) -> bool:
        """Start background simulation for match_id. Returns False if already running."""
        async with self._lock:
            self._paused.discard(match_id)
            if self.is_running(match_id):
                return False

            safe_interval = max(0.2, interval_seconds)
            self._intervals[match_id] = safe_interval
            task = asyncio.create_task(
                self._run_loop(match_id, session_factory, safe_interval),
                name=f"krikbuzz-sim-{match_id}",
            )
            self._tasks[match_id] = task
            logger.info(
                "Started simulator for match '%s' (interval=%.2fs).",
                match_id,
                safe_interval,
            )
            return True

    async def stop(self, match_id: str) -> bool:
        """Stop background simulation for match_id if running."""
        async with self._lock:
            self._paused.discard(match_id)
            self._intervals.pop(match_id, None)
            task = self._tasks.pop(match_id, None)
            if task is None or task.done():
                return False
            task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        logger.info("Stopped simulator for match '%s'.", match_id)
        return True

    async def stop_all(self) -> None:
        """Cancel all running simulator tasks cleanly on shutdown."""
        match_ids = list(self._tasks.keys())
        for match_id in match_ids:
            await self.stop(match_id)

    async def notify_ball(self, ball: Ball) -> None:
        for cb in list(self._callbacks):
            try:
                await cb(ball)
            except Exception as exc:
                logger.warning("Ball callback failed for seq=%s: %s", ball.seq, exc)

    async def notify_event(self, match_id: str, event: dict) -> None:
        for cb in list(self._event_callbacks):
            try:
                await cb(match_id, event)
            except Exception as exc:
                logger.warning(
                    "Event callback failed for match='%s' type='%s': %s",
                    match_id,
                    event.get("type"),
                    exc,
                )

    async def _run_loop(
        self,
        match_id: str,
        session_factory: sessionmaker[Session],
        interval_seconds: float,
    ) -> None:
        from app.models.match import Innings
        from app.services.innings_summary import schedule_innings_summary_generation

        while True:
            if match_id in self._paused:
                await asyncio.sleep(0.25)
                continue
            try:
                with session_factory() as db:
                    ball = simulate_one_delivery(db, match_id)
                    events = build_prediction_events_after_ball(
                        db,
                        match_id,
                        ball.innings,
                        ball.over_number,
                        ball.ball_number,
                        ball.is_legal,
                    )
                    inn_status = (
                        db.query(Innings.status)
                        .filter(
                            Innings.match_id == match_id,
                            Innings.innings_number == ball.innings,
                        )
                        .scalar()
                    )
                # 1. Broadcast ball IMMEDIATELY (never wait for AI commentary!)
                await self.notify_ball(ball)
                # 2. Schedule async commentary generation in the background
                schedule_commentary_generation(match_id, ball.seq, session_factory)
                # 3. If innings completed, schedule async innings summary once
                if inn_status == "completed":
                    schedule_innings_summary_generation(
                        match_id, ball.innings, session_factory
                    )
                # 4. Publish prediction / over-completion / leaderboard events
                for ev in events:
                    await self.notify_event(match_id, ev)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception(
                    "Simulator error on match '%s': %s", match_id, exc
                )
            await asyncio.sleep(interval_seconds)


simulator_manager = SimulatorManager()
