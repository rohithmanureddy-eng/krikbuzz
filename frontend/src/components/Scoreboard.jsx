import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import ConnectionStatus from "./ConnectionStatus";

function teamInitials(name = "") {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0])
    .join("")
    .toUpperCase();
}

function ballPillClass(label) {
  if (label === "W") {
    return "border-rose-500/60 bg-rose-500/20 text-rose-200";
  }
  if (label === "6") {
    return "border-emerald-400/70 bg-emerald-500/25 text-emerald-200";
  }
  if (label === "4") {
    return "border-sky-400/60 bg-sky-500/20 text-sky-200";
  }
  if (label.includes("Wd") || label.includes("Nb") || label.includes("B") || label.includes("Lb")) {
    return "border-amber-500/50 bg-amber-500/15 text-amber-200";
  }
  if (label === "0") {
    return "border-slate-700 bg-slate-800/70 text-slate-400";
  }
  return "border-slate-700 bg-slate-800 text-slate-100";
}

export default function Scoreboard({ scoreboard, connectionStatus = "disconnected" }) {
  if (!scoreboard) {
    return null;
  }

  const score = scoreboard.current_score;
  const battingStats = scoreboard.batting_stats || [];
  const bowlingStats = scoreboard.bowling_stats || [];
  const recentOvers = scoreboard.recent_overs || [];
  const chartData = [...recentOvers]
    .reverse()
    .map((ov) => ({
      over: `Ov ${ov.over_number + 1}`,
      runs: ov.runs,
      wickets: ov.wickets,
    }));

  return (
    <div className="space-y-6">
      {/* Main Broadcast Scoreboard Card */}
      <section
        aria-label="Live scoreboard"
        className="overflow-hidden rounded-2xl border border-slate-800/90 bg-gradient-to-br from-[#0f1a30] via-[#0b1222] to-[#08101f] shadow-xl shadow-black/25"
      >
        {/* Header Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 px-5 py-3.5 sm:px-6">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="rounded-md bg-slate-800/90 px-2 py-0.5 font-mono text-[11px] font-semibold uppercase text-slate-300">
              {scoreboard.id}
            </span>
            <h1 className="text-sm font-bold text-white sm:text-base">{scoreboard.name}</h1>
          </div>
          <div className="flex items-center gap-2.5">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
              {scoreboard.status.replace("_", " ")}
            </span>
            <ConnectionStatus status={connectionStatus} />
          </div>
        </div>

        {/* Score Area */}
        <div className="grid gap-6 p-5 sm:p-6 lg:grid-cols-3 lg:items-center">
          <div className="lg:col-span-2">
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex items-center gap-2">
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-500/15 font-mono text-sm font-bold text-emerald-300 ring-1 ring-emerald-500/30">
                  {teamInitials(score?.batting_team || scoreboard.team_a)}
                </span>
                <div>
                  <p className="text-xs uppercase tracking-wider text-emerald-400">
                    Innings {score?.innings_number || scoreboard.current_innings} · Batting
                  </p>
                  <p className="text-lg font-bold text-white sm:text-xl">
                    {score?.batting_team || scoreboard.team_a}
                  </p>
                </div>
              </div>
              <span className="text-xs font-medium text-slate-500">vs</span>
              <span className="text-sm font-semibold text-slate-300">
                {score?.bowling_team || scoreboard.team_b}
              </span>
            </div>

            <div className="mt-5 flex flex-wrap items-baseline gap-x-5 gap-y-2">
              <p className="font-mono text-4xl font-extrabold tracking-tight text-white sm:text-5xl">
                {score ? `${score.total_runs}/${score.wickets}` : "0/0"}
              </p>
              <p className="font-mono text-lg font-semibold text-slate-300">
                {score ? `${score.overs} ov` : "0.0 ov"}
              </p>
              <div className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1">
                <span className="text-[11px] font-semibold uppercase text-emerald-300">CRR</span>
                <span className="font-mono text-sm font-bold text-emerald-400">
                  {score ? score.run_rate.toFixed(2) : "0.00"}
                </span>
              </div>
              <span className="font-mono text-xs text-slate-500">
                seq #{scoreboard.latest_seq}
              </span>
            </div>
          </div>

          {/* Over Runs Mini Chart (Recharts) */}
          <div className="rounded-xl border border-slate-800/80 bg-[#070d19]/80 p-3.5">
            <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Runs Per Recent Over
            </p>
            {chartData.length > 0 ? (
              <div className="h-28 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData} margin={{ top: 4, right: 4, left: -24, bottom: 0 }}>
                    <XAxis
                      dataKey="over"
                      tick={{ fill: "#94a3b8", fontSize: 10 }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <YAxis
                      allowDecimals={false}
                      tick={{ fill: "#64748b", fontSize: 10 }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <Tooltip
                      cursor={{ fill: "rgba(16, 185, 129, 0.08)" }}
                      contentStyle={{
                        backgroundColor: "#0b1222",
                        borderColor: "#1e293b",
                        borderRadius: "0.75rem",
                        fontSize: "12px",
                        color: "#f8fafc",
                      }}
                    />
                    <Bar dataKey="runs" radius={[4, 4, 0, 0]}>
                      {chartData.map((entry) => (
                        <Cell
                          key={entry.over}
                          fill={entry.wickets > 0 ? "#f43f5e" : "#10b981"}
                        />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            ) : (
              <p className="py-8 text-center text-xs text-slate-500">
                No completed deliveries yet.
              </p>
            )}
          </div>
        </div>

        {/* Recent Overs Strip */}
        <div className="border-t border-slate-800/80 bg-[#080e1b]/80 px-5 py-3.5 sm:px-6">
          <p className="mb-2.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Recent Overs
          </p>
          {recentOvers.length > 0 ? (
            <div className="flex gap-3 overflow-x-auto pb-1">
              {recentOvers.map((ov) => (
                <div
                  key={`${ov.innings}-${ov.over_number}`}
                  className="shrink-0 rounded-xl border border-slate-800 bg-[#0b1222] px-3 py-2"
                >
                  <div className="mb-1.5 flex items-center justify-between gap-4 text-[11px]">
                    <span className="font-semibold text-slate-300">
                      Ov {ov.over_number + 1}
                    </span>
                    <span className="font-mono text-emerald-400">{ov.runs} runs</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {ov.balls.map((label, idx) => (
                      <span
                        key={idx}
                        className={`inline-flex h-6 min-w-6 items-center justify-center rounded-md border px-1.5 font-mono text-[11px] font-bold ${ballPillClass(label)}`}
                      >
                        {label}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-xs text-slate-500">Waiting for deliveries to populate overs.</p>
          )}
        </div>
      </section>

      {/* Batting & Bowling Statistics */}
      <div className="grid gap-6 xl:grid-cols-2">
        {/* Batting Table */}
        <section
          aria-label="Batting statistics"
          className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1222]"
        >
          <div className="border-b border-slate-800/80 px-5 py-3.5">
            <h2 className="text-xs font-bold uppercase tracking-wider text-emerald-400">
              Batting — {score?.batting_team || scoreboard.team_a}
            </h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[360px] text-left text-xs">
              <thead className="bg-slate-900/60 text-[11px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-4 py-2.5 font-semibold">Batter</th>
                  <th className="px-3 py-2.5 text-right font-semibold">R</th>
                  <th className="px-3 py-2.5 text-right font-semibold">B</th>
                  <th className="px-3 py-2.5 text-right font-semibold">4s</th>
                  <th className="px-3 py-2.5 text-right font-semibold">6s</th>
                  <th className="px-4 py-2.5 text-right font-semibold">SR</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {battingStats.length > 0 ? (
                  battingStats.map((batter) => (
                    <tr key={batter.name} className="transition hover:bg-slate-800/30">
                      <td className="px-4 py-2.5 font-medium text-white">
                        {batter.name}
                        {batter.is_out ? (
                          <span className="ml-1.5 text-[10px] font-semibold uppercase text-rose-400">
                            out
                          </span>
                        ) : (
                          <span className="ml-1 text-emerald-400">*</span>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono font-bold text-white">
                        {batter.runs}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono text-slate-300">
                        {batter.balls}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono text-sky-300">
                        {batter.fours}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono text-emerald-300">
                        {batter.sixes}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono text-slate-300">
                        {batter.strike_rate.toFixed(1)}
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={6} className="px-4 py-6 text-center text-slate-500">
                      No batting stats recorded for this innings yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* Bowling Table */}
        <section
          aria-label="Bowling statistics"
          className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1222]"
        >
          <div className="border-b border-slate-800/80 px-5 py-3.5">
            <h2 className="text-xs font-bold uppercase tracking-wider text-emerald-400">
              Bowling — {score?.bowling_team || scoreboard.team_b}
            </h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[340px] text-left text-xs">
              <thead className="bg-slate-900/60 text-[11px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-4 py-2.5 font-semibold">Bowler</th>
                  <th className="px-3 py-2.5 text-right font-semibold">O</th>
                  <th className="px-3 py-2.5 text-right font-semibold">R</th>
                  <th className="px-3 py-2.5 text-right font-semibold">W</th>
                  <th className="px-4 py-2.5 text-right font-semibold">ECON</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {bowlingStats.length > 0 ? (
                  bowlingStats.map((bowler) => (
                    <tr key={bowler.name} className="transition hover:bg-slate-800/30">
                      <td className="px-4 py-2.5 font-medium text-white">{bowler.name}</td>
                      <td className="px-3 py-2.5 text-right font-mono text-slate-300">
                        {bowler.overs}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono text-slate-300">
                        {bowler.runs_conceded}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono font-bold text-rose-300">
                        {bowler.wickets}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono text-emerald-300">
                        {bowler.economy.toFixed(2)}
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                      No bowling stats recorded for this innings yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}
