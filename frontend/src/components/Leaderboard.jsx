import { useCallback, useEffect, useState } from "react";
import { RefreshCw, Trophy } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { fetchLeaderboard, getApiErrorMessage } from "../services/api";

function rankBadgeClass(rank) {
  if (rank === 1) return "bg-amber-400/20 text-amber-300 ring-amber-400/40";
  if (rank === 2) return "bg-slate-300/20 text-slate-200 ring-slate-300/40";
  if (rank === 3) return "bg-orange-400/20 text-orange-300 ring-orange-400/40";
  return "bg-slate-800 text-slate-400 ring-slate-700";
}

export default function Leaderboard({ matchId, refreshKey = 0 }) {
  const { user } = useAuth();
  const [entries, setEntries] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadLeaderboard = useCallback(
    async ({ silent = false } = {}) => {
      if (!matchId) return;
      if (!silent) setLoading(true);
      setError("");
      try {
        const data = await fetchLeaderboard(matchId);
        setEntries(Array.isArray(data?.leaderboard) ? data.leaderboard : []);
      } catch (err) {
        setError(getApiErrorMessage(err, "Unable to load leaderboard."));
      } finally {
        setLoading(false);
      }
    },
    [matchId]
  );

  useEffect(() => {
    loadLeaderboard({ silent: refreshKey > 0 });
  }, [loadLeaderboard, refreshKey]);

  return (
    <section
      aria-label="Prediction leaderboard"
      className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1222]"
    >
      <div className="flex items-center justify-between border-b border-slate-800/80 px-5 py-3.5">
        <div className="flex items-center gap-2">
          <Trophy className="h-4 w-4 text-amber-400" aria-hidden="true" />
          <h2 className="text-xs font-bold uppercase tracking-wider text-emerald-400">
            Leaderboard
          </h2>
        </div>
        <button
          type="button"
          onClick={() => loadLeaderboard({ silent: true })}
          aria-label="Refresh leaderboard"
          className="rounded-lg p-1 text-slate-400 transition hover:bg-slate-800 hover:text-white"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>

      <div className="p-4">
        {loading && (
          <div className="space-y-2.5" aria-busy="true" aria-label="Loading leaderboard">
            {[0, 1, 2].map((i) => (
              <div
                key={i}
                className="h-10 animate-pulse rounded-xl border border-slate-800/70 bg-slate-900/60"
              />
            ))}
          </div>
        )}

        {!loading && error && (
          <div role="alert" className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-4 text-center">
            <p className="text-xs text-rose-200">{error}</p>
            <button
              type="button"
              onClick={() => loadLeaderboard()}
              className="mt-2.5 rounded-lg bg-rose-500/20 px-3 py-1 text-xs font-semibold text-white hover:bg-rose-500/30"
            >
              Retry
            </button>
          </div>
        )}

        {!loading && !error && entries.length === 0 && (
          <p className="py-6 text-center text-xs text-slate-500">
            No predictions yet for this match. Be the first to get on the board!
          </p>
        )}

        {!loading && !error && entries.length > 0 && (
          <ul className="space-y-2">
            {entries.map((entry) => {
              const isMe = user && user.id === entry.user_id;
              return (
                <li
                  key={entry.user_id}
                  className={[
                    "flex items-center justify-between gap-3 rounded-xl border px-3 py-2.5 text-xs transition",
                    isMe
                      ? "border-emerald-500/50 bg-emerald-500/10"
                      : "border-slate-800/70 bg-slate-900/50",
                  ].join(" ")}
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span
                      className={`inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-lg font-mono text-[11px] font-bold ring-1 ${rankBadgeClass(entry.rank)}`}
                    >
                      {entry.rank}
                    </span>
                    <div className="min-w-0">
                      <p className="truncate font-semibold text-white">
                        {entry.username}
                        {isMe && (
                          <span className="ml-1.5 text-[10px] font-bold uppercase text-emerald-400">
                            (You)
                          </span>
                        )}
                      </p>
                      <p className="text-[10px] text-slate-500">
                        {entry.predictions_scored} scored · {entry.correct_predictions} exact
                      </p>
                    </div>
                  </div>
                  <span className="shrink-0 font-mono text-sm font-extrabold text-emerald-400">
                    {entry.total_points}
                    <span className="ml-0.5 text-[10px] font-medium text-slate-400">pts</span>
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
