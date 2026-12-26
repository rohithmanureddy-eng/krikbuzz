"""Authoritative cricket scoring engine backed by PostgreSQL/SQLAlchemy."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ball import Ball
from app.models.match import Innings, Match
from app.schemas.match import (
    BatterStat,
    BowlerStat,
    InningsRead,
    MatchScoreboardResponse,
    MatchSummaryResponse,
    OverSummary,
)

ILLEGAL_EXTRA_TYPES = frozenset({"wide", "no_ball"})
MAX_WICKETS_PER_INNINGS = 10
MAX_OVERS_PER_INNINGS = 20
MAX_LEGAL_BALLS_PER_INNINGS = MAX_OVERS_PER_INNINGS * 6


@dataclass(frozen=True)
class DeliveryInput:
    """Validated inputs for recording a single cricket delivery."""

    batter: str
    bowler: str
    runs_batter: int = 0
    extras: int = 0
    extra_type: Optional[str] = None  # None | 'wide' | 'no_ball' | 'bye' | 'leg_bye'
    is_wicket: bool = False
    wicket_type: Optional[str] = None
    commentary: Optional[str] = None


def format_overs(legal_balls: int) -> str:
    """Convert legal balls into standard cricket overs notation (e.g. 14 -> '2.2')."""
    if legal_balls < 0:
        return "0.0"
    return f"{legal_balls // 6}.{legal_balls % 6}"


def calculate_run_rate(total_runs: int, legal_balls: int) -> float:
    """Calculate runs per over (0.0 when no legal balls bowled)."""
    if legal_balls <= 0:
        return 0.0
    return round(total_runs / (legal_balls / 6.0), 2)


def is_legal_delivery(extra_type: Optional[str]) -> bool:
    """Wides and no-balls are illegal deliveries; everything else counts."""
    if not extra_type:
        return True
    return extra_type.lower() not in ILLEGAL_EXTRA_TYPES


def get_next_seq(db: Session, match_id: str) -> int:
    """Return the next monotonic sequence number for a match."""
    current_max = db.execute(
        select(func.max(Ball.seq)).where(Ball.match_id == match_id)
    ).scalar_one_or_none()
    return (current_max or 0) + 1


def ensure_active_innings(db: Session, match: Match) -> Innings:
    """Fetch the current innings row, creating it if missing."""
    innings = db.execute(
        select(Innings).where(
            Innings.match_id == match.id,
            Innings.innings_number == match.current_innings,
        )
    ).scalar_one_or_none()
    if innings is not None:
        return innings

    is_odd = match.current_innings % 2 == 1
    batting_team = match.team_a if is_odd else match.team_b
    bowling_team = match.team_b if is_odd else match.team_a
    innings = Innings(
        match_id=match.id,
        innings_number=match.current_innings,
        batting_team=batting_team,
        bowling_team=bowling_team,
        total_runs=0,
        wickets=0,
        legal_balls=0,
        status="live",
    )
    db.add(innings)
    db.flush()
    return innings


def _ball_label(ball: Ball) -> str:
    if ball.is_wicket:
        return "W"
    if ball.extra_type == "wide":
        return f"{ball.total_runs}Wd" if ball.total_runs > 1 else "Wd"
    if ball.extra_type == "no_ball":
        return f"{ball.total_runs}Nb" if ball.total_runs > 1 else "Nb"
    if ball.extra_type == "bye":
        return f"{ball.extras}B"
    if ball.extra_type == "leg_bye":
        return f"{ball.extras}Lb"
    return str(ball.total_runs)


def record_delivery(
    db: Session,
    match_id: str,
    delivery: DeliveryInput,
    *,
    auto_advance_innings: bool = True,
    continuous_demo: bool = False,
) -> Ball:
    """Persist a single delivery and update authoritative match/innings scores.

    Caller owns commit/rollback or can use this inside a transaction.
    """
    match = db.get(Match, match_id)
    if match is None:
        raise ValueError(f"Match '{match_id}' not found.")

    innings = ensure_active_innings(db, match)
    if innings.status == "completed" and auto_advance_innings:
        match.current_innings += 1
        innings = ensure_active_innings(db, match)

    extra_type = delivery.extra_type.lower() if delivery.extra_type else None
    legal = is_legal_delivery(extra_type)
    runs_batter = max(0, delivery.runs_batter)
    extras = max(0, delivery.extras)
    total_runs = runs_batter + extras

    # Wides / no-balls stay in the current over without incrementing legal_balls.
    over_number = innings.legal_balls // 6
    ball_number = (innings.legal_balls % 6) + 1 if legal else (innings.legal_balls % 6)

    seq = get_next_seq(db, match_id)

    ball = Ball(
        match_id=match_id,
        innings=innings.innings_number,
        seq=seq,
        over_number=over_number,
        ball_number=ball_number,
        batter=delivery.batter,
        bowler=delivery.bowler,
        runs_batter=runs_batter,
        extras=extras,
        total_runs=total_runs,
        extra_type=extra_type,
        is_wicket=delivery.is_wicket,
        wicket_type=delivery.wicket_type if delivery.is_wicket else None,
        is_legal=legal,
        commentary=delivery.commentary,
    )
    db.add(ball)

    innings.total_runs += total_runs
    if legal:
        innings.legal_balls += 1
    if delivery.is_wicket and innings.wickets < MAX_WICKETS_PER_INNINGS:
        innings.wickets += 1

    match.status = "live"
    innings.status = "live"

    innings_finished = (
        innings.wickets >= MAX_WICKETS_PER_INNINGS
        or innings.legal_balls >= MAX_LEGAL_BALLS_PER_INNINGS
    )
    if innings_finished and auto_advance_innings:
        innings.status = "completed"
        if innings.innings_number % 2 == 1 or continuous_demo:
            # Start next innings immediately (in demo mode, continues indefinitely).
            match.current_innings = innings.innings_number + 1
            ensure_active_innings(db, match)
        else:
            match.status = "completed"

    db.flush()
    return ball


def _to_innings_read(innings: Innings) -> InningsRead:
    return InningsRead(
        id=innings.id,
        match_id=innings.match_id,
        innings_number=innings.innings_number,
        batting_team=innings.batting_team,
        bowling_team=innings.bowling_team,
        total_runs=innings.total_runs,
        wickets=innings.wickets,
        legal_balls=innings.legal_balls,
        overs=format_overs(innings.legal_balls),
        run_rate=calculate_run_rate(innings.total_runs, innings.legal_balls),
        status=innings.status,
    )


def build_match_summary(db: Session, match: Match) -> MatchSummaryResponse:
    """Build compact match summary backed strictly by persisted tables."""
    latest_seq = (
        db.execute(
            select(func.max(Ball.seq)).where(Ball.match_id == match.id)
        ).scalar_one_or_none()
        or 0
    )
    current_innings = db.execute(
        select(Innings).where(
            Innings.match_id == match.id,
            Innings.innings_number == match.current_innings,
        )
    ).scalar_one_or_none()

    return MatchSummaryResponse(
        id=match.id,
        name=match.name,
        team_a=match.team_a,
        team_b=match.team_b,
        status=match.status,
        current_innings=match.current_innings,
        created_at=match.created_at,
        latest_seq=latest_seq,
        current_score=_to_innings_read(current_innings) if current_innings else None,
    )


def build_match_scoreboard(db: Session, match_id: str) -> Optional[MatchScoreboardResponse]:
    """Compute the authoritative scoreboard, stats, and recent overs from DB."""
    match = db.get(Match, match_id)
    if match is None:
        return None

    innings_rows = db.scalars(
        select(Innings)
        .where(Innings.match_id == match_id)
        .order_by(Innings.innings_number.asc())
    ).all()
    innings_reads = [_to_innings_read(row) for row in innings_rows]
    current_score = next(
        (i for i in innings_reads if i.innings_number == match.current_innings),
        innings_reads[-1] if innings_reads else None,
    )

    # Only the current innings is aggregated below; never load the whole history,
    # which grows without bound while the demo simulator runs.
    latest_seq = get_next_seq(db, match_id) - 1
    current_balls = db.scalars(
        select(Ball)
        .where(Ball.match_id == match_id, Ball.innings == match.current_innings)
        .order_by(Ball.seq.asc())
    ).all()

    bat_map: dict[str, dict[str, int | bool]] = {}
    bowl_map: dict[str, dict[str, int]] = {}
    over_groups: dict[tuple[int, int], list[Ball]] = defaultdict(list)

    for b in current_balls:
        over_groups[(b.innings, b.over_number)].append(b)

        bat = bat_map.setdefault(
            b.batter,
            {"runs": 0, "balls": 0, "fours": 0, "sixes": 0, "is_out": False},
        )
        bat["runs"] = int(bat["runs"]) + b.runs_batter
        if b.extra_type != "wide":
            bat["balls"] = int(bat["balls"]) + 1
        if b.runs_batter == 4:
            bat["fours"] = int(bat["fours"]) + 1
        elif b.runs_batter == 6:
            bat["sixes"] = int(bat["sixes"]) + 1
        if b.is_wicket:
            bat["is_out"] = True

        bowl = bowl_map.setdefault(
            b.bowler,
            {"legal_balls": 0, "runs": 0, "wickets": 0},
        )
        if b.is_legal:
            bowl["legal_balls"] += 1
        if b.extra_type not in ("bye", "leg_bye"):
            bowl["runs"] += b.total_runs
        if b.is_wicket and b.wicket_type != "run_out":
            bowl["wickets"] += 1

    batting_stats = [
        BatterStat(
            name=name,
            runs=int(s["runs"]),
            balls=int(s["balls"]),
            fours=int(s["fours"]),
            sixes=int(s["sixes"]),
            strike_rate=round((int(s["runs"]) / int(s["balls"])) * 100.0, 1)
            if int(s["balls"]) > 0
            else 0.0,
            is_out=bool(s["is_out"]),
        )
        for name, s in bat_map.items()
    ]
    batting_stats.sort(key=lambda x: (-x.runs, x.balls))

    bowling_stats = [
        BowlerStat(
            name=name,
            overs=format_overs(s["legal_balls"]),
            legal_balls=s["legal_balls"],
            runs_conceded=s["runs"],
            wickets=s["wickets"],
            economy=calculate_run_rate(s["runs"], s["legal_balls"]),
        )
        for name, s in bowl_map.items()
    ]
    bowling_stats.sort(key=lambda x: (-x.wickets, x.economy))

    sorted_overs = sorted(over_groups.keys(), reverse=True)[:6]
    recent_overs = [
        OverSummary(
            innings=inn,
            over_number=ov,
            runs=sum(x.total_runs for x in over_groups[(inn, ov)]),
            wickets=sum(1 for x in over_groups[(inn, ov)] if x.is_wicket),
            balls=[_ball_label(x) for x in over_groups[(inn, ov)]],
        )
        for inn, ov in sorted_overs
    ]

    return MatchScoreboardResponse(
        id=match.id,
        name=match.name,
        team_a=match.team_a,
        team_b=match.team_b,
        status=match.status,
        current_innings=match.current_innings,
        created_at=match.created_at,
        latest_seq=latest_seq,
        current_score=current_score,
        innings=innings_reads,
        batting_stats=batting_stats,
        bowling_stats=bowling_stats,
        recent_overs=recent_overs,
    )
