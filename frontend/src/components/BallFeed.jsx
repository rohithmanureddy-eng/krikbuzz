import { Activity } from "lucide-react";

function badgeMeta(ball) {
  if (ball.is_wicket) {
    return {
      text: "W",
      className: "border-rose-500/60 bg-rose-500/20 text-rose-200",
    };
  }
  if (ball.extra_type === "wide") {
    return {
      text: ball.total_runs > 1 ? `${ball.total_runs}Wd` : "Wd",
      className: "border-amber-500/50 bg-amber-500/15 text-amber-200",
    };
  }
  if (ball.extra_type === "no_ball") {
    return {
      text: ball.total_runs > 1 ? `${ball.total_runs}Nb` : "Nb",
      className: "border-amber-500/50 bg-amber-500/15 text-amber-200",
    };
  }
  if (ball.extra_type === "bye") {
    return {
      text: `${ball.extras}B`,
      className: "border-amber-500/40 bg-amber-500/10 text-amber-200",
    };
  }
  if (ball.extra_type === "leg_bye") {
    return {
      text: `${ball.extras}Lb`,
      className: "border-amber-500/40 bg-amber-500/10 text-amber-200",
    };
  }
  if (ball.runs_batter === 6) {
    return {
      text: "6",
      className: "border-emerald-400/70 bg-emerald-500/25 text-emerald-200",
    };
  }
  if (ball.runs_batter === 4) {
    return {
      text: "4",
      className: "border-sky-400/60 bg-sky-500/20 text-sky-200",
    };
  }
  return {
    text: String(ball.total_runs),
    className:
      ball.total_runs === 0
        ? "border-slate-700 bg-slate-800/70 text-slate-400"
        : "border-slate-600 bg-slate-800 text-slate-100",
  };
}

export default function BallFeed({ balls = [] }) {
  return (
    <section
      aria-label="Ball by ball feed"
      className="flex flex-col overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1222]"
    >
      <div className="flex items-center justify-between border-b border-slate-800/80 px-5 py-3.5">
        <div className="flex items-center gap-2">
          <Activity className="h-4 w-4 text-emerald-400" aria-hidden="true" />
          <h2 className="text-xs font-bold uppercase tracking-wider text-emerald-400">
            Ball-by-Ball Commentary
          </h2>
        </div>
        <span className="font-mono text-[11px] text-slate-400">
          {balls.length} {balls.length === 1 ? "ball" : "balls"}
        </span>
      </div>

      {balls.length === 0 ? (
        <div className="px-5 py-10 text-center text-sm text-slate-500">
          Waiting for the next delivery…
        </div>
      ) : (
        <ul className="max-h-[460px] divide-y divide-slate-800/60 overflow-y-auto">
          {balls.map((ball) => {
            const badge = badgeMeta(ball);
            return (
              <li
                key={ball.seq}
                className="flex items-start gap-3.5 px-5 py-3.5 transition hover:bg-slate-800/25"
              >
                <div className="flex shrink-0 flex-col items-center gap-1">
                  <span
                    className={`inline-flex h-9 min-w-9 items-center justify-center rounded-xl border px-2 font-mono text-xs font-extrabold ${badge.className}`}
                  >
                    {badge.text}
                  </span>
                  <span className="font-mono text-[10px] text-slate-500">
                    {ball.over_number}.{ball.ball_number}
                  </span>
                </div>

                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-xs font-semibold text-white">
                      {ball.bowler}{" "}
                      <span className="font-normal text-slate-400">to</span>{" "}
                      {ball.batter}
                    </p>
                    <span className="font-mono text-[10px] text-slate-500">
                      Inn {ball.innings} · #{ball.seq}
                    </span>
                  </div>

                  <p className="mt-1 text-xs leading-relaxed text-slate-300">
                    {ball.commentary ? (
                      ball.commentary
                    ) : (
                      <span className="italic text-slate-500">Generating commentary…</span>
                    )}
                  </p>

                  {(ball.extra_type || ball.is_wicket) && (
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {ball.is_wicket && (
                        <span className="rounded-md bg-rose-500/15 px-2 py-0.5 text-[10px] font-semibold uppercase text-rose-300">
                          Wicket{ball.wicket_type ? `: ${ball.wicket_type.replace("_", " ")}` : ""}
                        </span>
                      )}
                      {ball.extra_type && (
                        <span className="rounded-md bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold uppercase text-amber-300">
                          {ball.extra_type.replace("_", " ")} (+{ball.extras})
                        </span>
                      )}
                    </div>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
