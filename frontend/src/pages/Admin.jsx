import { useCallback, useEffect, useState } from "react";
import { Pause, Play, RefreshCw, ShieldCheck, Square, StepForward } from "lucide-react";
import ErrorState from "../components/ErrorState";
import LoadingSkeleton from "../components/LoadingSkeleton";
import {
  adminControlMatch,
  fetchAdminMatchStatus,
  fetchInningsSummary,
  getApiErrorMessage,
  simulateMatch,
} from "../services/api";

const MATCH_ID = "demo";

const STATE_BADGE = {
  running: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
  paused: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  stopped: "border-rose-500/40 bg-rose-500/15 text-rose-300",
};

export default function Admin() {
  const [status, setStatus] = useState(null);
  const [summaries, setSummaries] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState("");
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");

  const loadStatus = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setLoading(true);
    setError("");
    try {
      const data = await fetchAdminMatchStatus(MATCH_ID);
      setStatus(data);

      // Load summaries for any completed prior innings
      const completedCount = Math.max(0, (data?.current_innings || 1) - 1);
      if (completedCount > 0) {
        const results = await Promise.allSettled(
          Array.from({ length: completedCount }, (_, i) =>
            fetchInningsSummary(MATCH_ID, i + 1)
          )
        );
        setSummaries(
          results
            .filter((r) => r.status === "fulfilled" && r.value)
            .map((r) => r.value)
        );
      }
    } catch (err) {
      setError(getApiErrorMessage(err, "Unable to load admin match status."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadStatus();
    const timer = setInterval(() => loadStatus({ silent: true }), 4000);
    return () => clearInterval(timer);
  }, [loadStatus]);

  const runAction = async (action) => {
    setBusyAction(action);
    setError("");
    setFeedback("");
    try {
      if (action === "step") {
        await simulateMatch(MATCH_ID, "step");
        setFeedback("Simulated 1 delivery.");
      } else {
        const next = await adminControlMatch(MATCH_ID, action);
        setStatus(next);
        setFeedback(`Simulator action "${action}" completed (${next.simulator_state}).`);
      }
      await loadStatus({ silent: true });
    } catch (err) {
      setError(getApiErrorMessage(err, `Failed to execute "${action}".`));
    } finally {
      setBusyAction("");
    }
  };

  if (loading) {
    return <LoadingSkeleton rows={3} height="h-28" />;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400 ring-1 ring-emerald-500/30">
            <ShieldCheck className="h-5 w-5" aria-hidden="true" />
          </span>
          <div>
            <h1 className="text-xl font-bold text-white sm:text-2xl">Admin Console</h1>
            <p className="text-xs text-slate-400">
              Authorized controls for match <code className="text-emerald-400">#{MATCH_ID}</code>
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => loadStatus({ silent: true })}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900/60 px-3.5 py-2 text-xs font-medium text-slate-200 transition hover:border-slate-500"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          Refresh
        </button>
      </div>

      {error && <ErrorState title="Admin action failed" message={error} onRetry={loadStatus} />}

      {feedback && (
        <div
          role="status"
          className="rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-200"
        >
          {feedback}
        </div>
      )}

      {status && (
        <>
          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-2xl border border-slate-800/90 bg-[#0b1222] p-5">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                Simulator State
              </p>
              <span
                className={`mt-2.5 inline-flex rounded-full border px-3 py-1 text-xs font-bold uppercase tracking-wider ${
                  STATE_BADGE[status.simulator_state] || STATE_BADGE.stopped
                }`}
              >
                {status.simulator_state}
              </span>
            </div>

            <div className="rounded-2xl border border-slate-800/90 bg-[#0b1222] p-5">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                Current Score
              </p>
              <p className="mt-2 font-mono text-2xl font-extrabold text-white">
                {status.total_runs}/{status.wickets}
              </p>
              <p className="text-xs text-slate-400">
                {status.overs} ov · RR {status.run_rate.toFixed(2)}
              </p>
            </div>

            <div className="rounded-2xl border border-slate-800/90 bg-[#0b1222] p-5">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                Innings
              </p>
              <p className="mt-2 font-mono text-2xl font-extrabold text-emerald-400">
                #{status.current_innings}
              </p>
              <p className="text-xs capitalize text-slate-400">{status.match_status}</p>
            </div>

            <div className="rounded-2xl border border-slate-800/90 bg-[#0b1222] p-5">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                Sequence Cursor
              </p>
              <p className="mt-2 font-mono text-2xl font-extrabold text-white">
                #{status.latest_seq}
              </p>
              <p className="text-xs text-slate-400">
                {status.interval_seconds ? `Every ${status.interval_seconds}s` : "Idle"}
              </p>
            </div>
          </section>

          <section className="rounded-2xl border border-slate-800/90 bg-[#0b1222] p-5">
            <h2 className="text-xs font-bold uppercase tracking-wider text-emerald-400">
              Simulator Controls
            </h2>
            <div className="mt-4 flex flex-wrap gap-3">
              {[
                { key: "start", label: "Start", icon: Play, style: "bg-emerald-500 text-slate-950 hover:bg-emerald-400" },
                { key: "pause", label: "Pause", icon: Pause, style: "bg-amber-500/20 text-amber-200 border border-amber-500/40 hover:bg-amber-500/30" },
                { key: "resume", label: "Resume", icon: Play, style: "bg-sky-500/20 text-sky-200 border border-sky-500/40 hover:bg-sky-500/30" },
                { key: "stop", label: "Stop", icon: Square, style: "bg-rose-500/20 text-rose-200 border border-rose-500/40 hover:bg-rose-500/30" },
                { key: "step", label: "Simulate 1 Ball", icon: StepForward, style: "bg-slate-800 text-white border border-slate-700 hover:bg-slate-700" },
              ].map(({ key, label, icon: Icon, style }) => (
                <button
                  key={key}
                  type="button"
                  disabled={Boolean(busyAction)}
                  onClick={() => runAction(key)}
                  className={`inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-xs font-bold transition disabled:opacity-50 ${style}`}
                >
                  <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{busyAction === key ? "Working…" : label}</span>
                </button>
              ))}
            </div>
          </section>
        </>
      )}

      <section className="rounded-2xl border border-slate-800/90 bg-[#0b1222] p-5">
        <h2 className="text-xs font-bold uppercase tracking-wider text-emerald-400">
          Completed Innings Summaries
        </h2>
        {summaries.length === 0 ? (
          <p className="mt-3 text-xs text-slate-500">
            No completed innings yet. Summaries generate automatically when an innings finishes.
          </p>
        ) : (
          <div className="mt-4 space-y-4">
            {summaries.map((sum) => (
              <article
                key={sum.innings_number}
                className="rounded-xl border border-slate-800 bg-slate-900/60 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-bold text-white">
                    Innings {sum.innings_number}: {sum.batting_team} — {sum.total_runs}/{sum.wickets}{" "}
                    ({sum.overs} ov)
                  </h3>
                  <span className="font-mono text-xs text-emerald-400">
                    RR {sum.run_rate.toFixed(2)}
                  </span>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-slate-300">{sum.summary_text}</p>
                {sum.highlights?.length > 0 && (
                  <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-slate-400">
                    {sum.highlights.map((h, i) => (
                      <li key={i}>{h}</li>
                    ))}
                  </ul>
                )}
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
