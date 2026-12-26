"""Idempotent, grounded innings summary generation service."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.models.ball import Ball
from app.models.match import Innings
from app.models.summary import InningsSummary
from app.schemas.admin import InningsSummaryResponse
from app.services.ai_service import _call_gemini, _gemini_configured
from app.services.scoring import calculate_run_rate, format_overs
from app.services.websocket_manager import ws_manager

logger = logging.getLogger("krikbuzz.summary")

_in_flight_summaries: set[tuple[str, int]] = set()
_summary_lock = asyncio.Lock()


def to_summary_response(row: InningsSummary) -> InningsSummaryResponse:
    try:
        highlights = json.loads(row.highlights_json)
        if not isinstance(highlights, list):
            highlights = []
    except json.JSONDecodeError:
        highlights = []

    return InningsSummaryResponse(
        match_id=row.match_id,
        innings_number=row.innings_number,
        batting_team=row.batting_team,
        bowling_team=row.bowling_team,
        total_runs=row.total_runs,
        wickets=row.wickets,
        legal_balls=row.legal_balls,
        overs=row.overs,
        run_rate=row.run_rate,
        top_scorer=row.top_scorer,
        best_bowler=row.best_bowler,
        highlights=[str(h) for h in highlights],
        summary_text=row.summary_text,
        provider=row.provider,
        created_at=row.created_at,
    )


def _compute_innings_recap_facts(
    db: Session, match_id: str, innings: Innings
) -> dict:
    balls = db.scalars(
        select(Ball)
        .where(Ball.match_id == match_id, Ball.innings == innings.innings_number)
        .order_by(Ball.seq.asc())
    ).all()

    bat_runs: dict[str, list[int]] = {}
    bowl_stats: dict[str, list[int]] = {}
    fours = 0
    sixes = 0
    wkt_count = 0

    for b in balls:
        br = bat_runs.setdefault(b.batter, [0, 0])  # [runs, balls]
        br[0] += b.runs_batter
        if b.extra_type != "wide":
            br[1] += 1

        bs = bowl_stats.setdefault(b.bowler, [0, 0, 0])  # [wickets, runs, legal_balls]
        if b.is_legal:
            bs[2] += 1
        if b.extra_type not in ("bye", "leg_bye"):
            bs[1] += b.total_runs
        if b.is_wicket and b.wicket_type != "run_out":
            bs[0] += 1

        if b.runs_batter == 4:
            fours += 1
        elif b.runs_batter == 6:
            sixes += 1
        if b.is_wicket:
            wkt_count += 1

    top_scorer: Optional[str] = None
    if bat_runs:
        name, (runs, faced) = max(bat_runs.items(), key=lambda item: (item[1][0], -item[1][1]))
        top_scorer = f"{name}: {runs} ({faced})"

    best_bowler: Optional[str] = None
    if bowl_stats:
        name, (wkts, conceded, legal_b) = max(
            bowl_stats.items(), key=lambda item: (item[1][0], -item[1][1])
        )
        best_bowler = f"{name}: {wkts}/{conceded} ({format_overs(legal_b)} ov)"

    overs_str = format_overs(innings.legal_balls)
    rr = calculate_run_rate(innings.total_runs, innings.legal_balls)

    highlights = [
        f"{innings.batting_team} posted {innings.total_runs}/{innings.wickets} in {overs_str} overs (RR {rr:.2f}).",
        f"Boundaries hit: {fours} four(s) and {sixes} six(es); {wkt_count} wicket(s) fell.",
        f"Top performer: {top_scorer or 'No batting data'} | Bowling: {best_bowler or 'No bowling data'}.",
    ]

    return {
        "overs": overs_str,
        "run_rate": rr,
        "top_scorer": top_scorer,
        "best_bowler": best_bowler,
        "highlights": highlights,
        "fours": fours,
        "sixes": sixes,
        "wickets_fallen": wkt_count,
    }


async def generate_and_persist_innings_summary(
    match_id: str,
    innings_number: int,
    session_factory: sessionmaker[Session],
) -> Optional[InningsSummary]:
    """Generate and persist a summary once per COMPLETED innings."""
    key = (match_id, innings_number)
    async with _summary_lock:
        if key in _in_flight_summaries:
            return None
        _in_flight_summaries.add(key)

    try:
        with session_factory() as db:
            existing = db.execute(
                select(InningsSummary).where(
                    InningsSummary.match_id == match_id,
                    InningsSummary.innings_number == innings_number,
                )
            ).scalar_one_or_none()
            if existing is not None:
                return existing

            innings = db.execute(
                select(Innings).where(
                    Innings.match_id == match_id,
                    Innings.innings_number == innings_number,
                )
            ).scalar_one_or_none()
            if innings is None or innings.status != "completed":
                return None

            facts = _compute_innings_recap_facts(db, match_id, innings)
            batting_team = innings.batting_team
            bowling_team = innings.bowling_team
            total_runs = innings.total_runs
            wickets = innings.wickets
            legal_balls = innings.legal_balls

        fallback_text = (
            f"{batting_team} finished on {total_runs}/{wickets} in {facts['overs']} overs "
            f"(run rate {facts['run_rate']:.2f}). "
            f"Top scorer: {facts['top_scorer'] or 'N/A'}. "
            f"Best bowling: {facts['best_bowler'] or 'N/A'}."
        )

        summary_text = fallback_text
        provider = "fallback"

        configured, api_key, model, timeout_s = _gemini_configured()
        if configured:
            try:
                prompt = (
                    "Summarize this completed cricket innings in 2 short sentences using ONLY "
                    "these verified facts. Never invent names or statistics:\n"
                    + json.dumps(
                        {
                            "batting_team": batting_team,
                            "bowling_team": bowling_team,
                            "total_runs": total_runs,
                            "wickets": wickets,
                            "overs": facts["overs"],
                            "run_rate": facts["run_rate"],
                            "top_scorer": facts["top_scorer"],
                            "best_bowler": facts["best_bowler"],
                            "fours": facts["fours"],
                            "sixes": facts["sixes"],
                        }
                    )
                )
                summary_text = await _call_gemini(
                    "You are a concise cricket analyst. Stick strictly to the provided JSON.",
                    prompt,
                    api_key=api_key,
                    model=model,
                    timeout_s=timeout_s,
                    max_tokens=120,
                )
                provider = "gemini"
            except Exception as exc:
                logger.warning(
                    "AI summary failed for %s inn=%s (%s); using grounded fallback.",
                    match_id,
                    innings_number,
                    type(exc).__name__,
                )

        with session_factory() as db:
            row = InningsSummary(
                match_id=match_id,
                innings_number=innings_number,
                batting_team=batting_team,
                bowling_team=bowling_team,
                total_runs=total_runs,
                wickets=wickets,
                legal_balls=legal_balls,
                overs=facts["overs"],
                run_rate=facts["run_rate"],
                top_scorer=facts["top_scorer"],
                best_bowler=facts["best_bowler"],
                highlights_json=json.dumps(facts["highlights"]),
                summary_text=summary_text,
                provider=provider,
            )
            db.add(row)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                return db.execute(
                    select(InningsSummary).where(
                        InningsSummary.match_id == match_id,
                        InningsSummary.innings_number == innings_number,
                    )
                ).scalar_one_or_none()
            db.refresh(row)

        await ws_manager.publish_event(
            match_id,
            {
                "type": "innings_summary",
                "match_id": match_id,
                "innings": innings_number,
                "summary": to_summary_response(row).model_dump(mode="json"),
            },
        )
        return row
    finally:
        async with _summary_lock:
            _in_flight_summaries.discard(key)


def schedule_innings_summary_generation(
    match_id: str,
    innings_number: int,
    session_factory: sessionmaker[Session],
) -> asyncio.Task[Optional[InningsSummary]]:
    """Schedule async innings summary generation without blocking scoring."""
    return asyncio.create_task(
        generate_and_persist_innings_summary(match_id, innings_number, session_factory),
        name=f"krikbuzz-summary-{match_id}-{innings_number}",
    )
