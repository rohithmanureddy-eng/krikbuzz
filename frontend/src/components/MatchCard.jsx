import { Link } from "react-router-dom";
import { ArrowRight, Radio } from "lucide-react";

const STATUS_BADGE = {
  live: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
  innings_break: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  completed: "border-slate-600 bg-slate-800/80 text-slate-300",
  paused: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  scheduled: "border-sky-500/40 bg-sky-500/15 text-sky-300",
};

function teamInitials(name = "") {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase();
}

export default function MatchCard({ match }) {
  const score = match.current_score;
  const isLive = match.status === "live";
  const badgeClass = STATUS_BADGE[match.status] || STATUS_BADGE.scheduled;

  return (
    <article className="group flex flex-col justify-between rounded-2xl border border-slate-800/90 bg-[#0b1222] p-5 transition hover:border-emerald-500/40 hover:bg-[#0d1629]">
      <div>
        <div className="flex items-center justify-between gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider ${badgeClass}`}
          >
            {isLive && (
              <Radio className="h-3 w-3 animate-pulse text-emerald-400" aria-hidden="true" />
            )}
            {match.status.replace("_", " ")}
          </span>
          <span className="font-mono text-[11px] text-slate-500">#{match.id}</span>
        </div>

        <h2 className="mt-3 text-base font-bold text-white">{match.name}</h2>

        <div className="mt-4 space-y-2.5">
          {[match.team_a, match.team_b].map((team) => {
            const isBatting = score && score.batting_team === team;
            return (
              <div
                key={team}
                className="flex items-center justify-between rounded-xl border border-slate-800/70 bg-slate-900/50 px-3 py-2"
              >
                <div className="flex items-center gap-2.5">
                  <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-500/15 font-mono text-xs font-bold text-emerald-300 ring-1 ring-emerald-500/25">
                    {teamInitials(team)}
                  </span>
                  <span className="text-sm font-medium text-slate-100">{team}</span>
                </div>
                {isBatting ? (
                  <div className="text-right">
                    <span className="font-mono text-sm font-bold text-white">
                      {score.total_runs}/{score.wickets}
                    </span>
                    <span className="ml-1.5 font-mono text-xs text-slate-400">
                      ({score.overs})
                    </span>
                  </div>
                ) : (
                  <span className="text-xs text-slate-500">
                    {score ? "Bowling" : "Yet to bat"}
                  </span>
                )}
              </div>
            );
          })}
        </div>
      </div>

      <div className="mt-5 flex items-center justify-between border-t border-slate-800/80 pt-4">
        <div className="text-xs text-slate-400">
          {score ? (
            <>
              Innings <span className="font-semibold text-slate-200">{score.innings_number}</span>
              {" · "}RR{" "}
              <span className="font-mono font-semibold text-emerald-400">
                {score.run_rate.toFixed(2)}
              </span>
            </>
          ) : (
            "Waiting for first delivery"
          )}
        </div>
        <Link
          to={`/match/${encodeURIComponent(match.id)}`}
          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 focus:outline-none focus:ring-2 focus:ring-emerald-400/60"
        >
          View Match
          <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
        </Link>
      </div>
    </article>
  );
}
