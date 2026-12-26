import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, User } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";
import ErrorState from "../components/ErrorState";
import LoadingSkeleton from "../components/LoadingSkeleton";
import { fetchCricketPlayerProfile, getApiErrorMessage } from "../services/api";

const BATTING_LABELS = [
  ["m", "Matches"],
  ["inn", "Innings"],
  ["runs", "Runs"],
  ["hs", "Highest"],
  ["avg", "Average"],
  ["sr", "Strike Rate"],
  ["100s", "100s"],
  ["50s", "50s"],
  ["4s", "4s"],
  ["6s", "6s"],
];

const BOWLING_LABELS = [
  ["m", "Matches"],
  ["inn", "Innings"],
  ["b", "Balls"],
  ["wkts", "Wickets"],
  ["runs", "Runs"],
  ["avg", "Average"],
  ["econ", "Economy"],
  ["bbi", "Best (Inns)"],
  ["bbm", "Best (Match)"],
  ["5w", "5W"],
];

const FORMAT_LABELS = {
  test: "Test",
  odi: "ODI",
  t20i: "T20I",
  t20: "T20",
  ipl: "IPL",
};

function StatGrid({ title, stats, labels }) {
  const entries = labels.filter(([key]) => stats && stats[key] !== undefined && stats[key] !== "");
  if (entries.length === 0) {
    return (
      <div className="rounded-2xl border border-slate-800/90 bg-[#0b1222] p-5">
        <h3 className="text-xs font-bold uppercase tracking-wider text-emerald-400">{title}</h3>
        <p className="mt-3 text-xs text-slate-500">
          No {title.toLowerCase()} published for this format.
        </p>
      </div>
    );
  }
  return (
    <div className="rounded-2xl border border-slate-800/90 bg-[#0b1222] p-5">
      <h3 className="text-xs font-bold uppercase tracking-wider text-emerald-400">{title}</h3>
      <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-5">
        {entries.map(([key, label]) => (
          <div
            key={key}
            className="rounded-xl border border-slate-800/80 bg-slate-900/50 px-3 py-2.5"
          >
            <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              {label}
            </p>
            <p className="mt-1 font-mono text-base font-bold text-white">{stats[key]}</p>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function PlayerProfile() {
  const { playerId } = useParams();
  const navigate = useNavigate();
  const [payload, setPayload] = useState(null);
  const [selectedFormat, setSelectedFormat] = useState("");
  const [imageError, setImageError] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    setImageError(false);
    try {
      const data = await fetchCricketPlayerProfile(playerId);
      setPayload(data);
      const fmts = Array.isArray(data?.formats) ? data.formats : [];
      if (fmts.length > 0) {
        const preferred = ["test", "odi", "t20i", "t20"].find((f) => fmts.includes(f));
        setSelectedFormat(preferred || fmts[0]);
      }
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not load player profile."));
    } finally {
      setLoading(false);
    }
  }, [playerId]);

  useEffect(() => {
    load();
  }, [load]);

  const player = payload?.player;
  const formats = Array.isArray(payload?.formats) ? payload.formats : [];
  const activeStats = (selectedFormat && payload?.stats?.[selectedFormat]) || {
    batting: {},
    bowling: {},
  };

  return (
    <div className="space-y-6">
      <button
        type="button"
        onClick={() => navigate(-1)}
        className="inline-flex items-center gap-2 text-xs font-semibold text-slate-400 transition hover:text-emerald-400"
      >
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
        Back
      </button>

      {loading && <LoadingSkeleton rows={3} height="h-28" />}
      {!loading && error && (
        <ErrorState title="Player profile unavailable" message={error} onRetry={load} />
      )}

      {!loading && !error && !player && (
        <div className="rounded-2xl border border-amber-500/35 bg-amber-500/10 p-6 text-xs text-amber-100">
          {payload?.message || "Player profile is not available from the provider."}
        </div>
      )}

      {!loading && !error && player && (
        <>
          {(payload?.quota_exceeded || payload?.stale) && payload?.message && (
            <div className="rounded-2xl border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
              {payload.message}
            </div>
          )}

          <section className="flex flex-col gap-5 rounded-2xl border border-slate-800/90 bg-gradient-to-br from-[#0f1a30] to-[#0b1222] p-5 sm:flex-row sm:items-center sm:p-6">
            <div className="flex h-24 w-24 shrink-0 items-center justify-center overflow-hidden rounded-2xl border border-slate-700 bg-slate-900">
              {player.image_url && !imageError ? (
                <img
                  src={player.image_url}
                  alt={player.name}
                  className="h-full w-full object-cover"
                  onError={() => setImageError(true)}
                />
              ) : (
                <User className="h-10 w-10 text-slate-500" aria-hidden="true" />
              )}
            </div>
            <div className="min-w-0 flex-1">
              <h1 className="text-2xl font-bold text-white">{player.name}</h1>
              <p className="mt-1 text-sm text-emerald-300">
                {player.role || "Role unavailable"} · {player.country || "Country unavailable"}
              </p>
              <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1.5 text-xs text-slate-300">
                <span>
                  <strong className="text-slate-400">Batting:</strong>{" "}
                  {player.batting_style || "Unavailable"}
                </span>
                <span>
                  <strong className="text-slate-400">Bowling:</strong>{" "}
                  {player.bowling_style || "Unavailable"}
                </span>
                {player.date_of_birth && (
                  <span>
                    <strong className="text-slate-400">Born:</strong>{" "}
                    {player.date_of_birth.slice(0, 10)}
                  </span>
                )}
                {player.place_of_birth && (
                  <span>
                    <strong className="text-slate-400">From:</strong> {player.place_of_birth}
                  </span>
                )}
              </div>
            </div>
          </section>

          {formats.length > 0 ? (
            <div className="space-y-4">
              <div className="flex flex-wrap gap-2">
                {formats.map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    onClick={() => setSelectedFormat(fmt)}
                    className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                      selectedFormat === fmt
                        ? "bg-emerald-500 text-slate-950"
                        : "border border-slate-800 bg-[#0b1222] text-slate-400 hover:text-white"
                    }`}
                  >
                    {FORMAT_LABELS[fmt] || fmt.toUpperCase()}
                  </button>
                ))}
              </div>
              <StatGrid
                title="Batting Statistics"
                stats={activeStats.batting}
                labels={BATTING_LABELS}
              />
              <StatGrid
                title="Bowling Statistics"
                stats={activeStats.bowling}
                labels={BOWLING_LABELS}
              />
            </div>
          ) : (
            <div className="rounded-2xl border border-slate-800 bg-[#0b1222] p-6 text-center text-xs text-slate-400">
              No Test, ODI, or T20 career statistics are published by CricketData.org for this player.
            </div>
          )}

          <section className="rounded-2xl border border-slate-800/90 bg-[#0b1222] p-5">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
              Recent Performances &amp; Match History
            </h3>
            {payload?.recent_available &&
            Array.isArray(payload?.recent_performances) &&
            payload.recent_performances.length > 0 ? (
              <ul className="mt-3 divide-y divide-slate-800/70 text-xs text-slate-300">
                {payload.recent_performances.map((perf, idx) => (
                  <li key={idx} className="py-2">
                    {perf.summary || JSON.stringify(perf)}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-xs text-slate-400">
                {payload?.recent_message ||
                  "Recent match-by-match performances are not provided by CricketData.org."}
              </p>
            )}
          </section>
        </>
      )}
    </div>
  );
}
