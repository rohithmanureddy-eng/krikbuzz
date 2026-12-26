import { useCallback, useEffect, useState } from "react";
import { ArrowRight, Globe2, Radio, RefreshCw, Search } from "lucide-react";
import { Link } from "react-router-dom";
import EmptyState from "../components/EmptyState";
import ErrorState from "../components/ErrorState";
import LoadingSkeleton from "../components/LoadingSkeleton";
import MatchCard from "../components/MatchCard";
import {
  fetchExternalMatches,
  fetchMatches,
  getApiErrorMessage,
} from "../services/api";

function formatMatchTimeIST(match) {
  const raw = match?.start_time_ist;
  if (!raw) return match?.date_ist || match?.date || "";
  const dt = new Date(raw);
  if (Number.isNaN(dt.getTime())) return match?.date_ist || match?.date || "";
  return dt.toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
  }) + " IST";
}

function scopeBadgeClasses(scope) {
  if (scope === "franchise") return "bg-fuchsia-500/15 text-fuchsia-300";
  if (scope === "domestic") return "bg-amber-500/15 text-amber-300";
  if (scope === "international") return "bg-indigo-500/20 text-indigo-300";
  return "bg-slate-800 text-slate-400";
}

function formatSyncTimeIST(ts) {
  if (!ts) return "Pending first sync";
  const dt = new Date(ts);
  if (Number.isNaN(dt.getTime())) return "Unknown";
  return (
    dt.toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    }) + " IST"
  );
}

const CATEGORIES = [
  { id: "live", label: "Live" },
  { id: "today", label: "Today" },
  { id: "upcoming", label: "Upcoming" },
  { id: "completed", label: "Completed" },
  { id: "all", label: "All" },
];

export default function Home() {
  const [demoMatches, setDemoMatches] = useState([]);
  const [demoLoading, setDemoLoading] = useState(true);
  const [demoError, setDemoError] = useState("");

  const [extMatches, setExtMatches] = useState([]);
  const [extCounts, setExtCounts] = useState(null);
  const [extConfigured, setExtConfigured] = useState(false);
  const [extMessage, setExtMessage] = useState("");
  const [extQuotaExceeded, setExtQuotaExceeded] = useState(false);
  const [extCooldownActive, setExtCooldownActive] = useState(false);
  const [extSyncMeta, setExtSyncMeta] = useState(null);
  const [extLoading, setExtLoading] = useState(true);
  const [extError, setExtError] = useState("");

  const [category, setCategory] = useState("live");
  const [scope, setScope] = useState("all");
  const [format, setFormat] = useState("all");
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");

  const loadDemoMatches = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setDemoLoading(true);
    setDemoError("");
    try {
      const data = await fetchMatches();
      setDemoMatches(Array.isArray(data?.matches) ? data.matches : []);
    } catch (err) {
      setDemoError(getApiErrorMessage(err, "Failed to load demo match."));
    } finally {
      setDemoLoading(false);
    }
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQuery(query), 250);
    return () => clearTimeout(timer);
  }, [query]);

  const loadRealMatches = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setExtLoading(true);
    setExtError("");
    try {
      const data = await fetchExternalMatches({ category, scope, format, q: debouncedQuery });
      setExtConfigured(Boolean(data?.configured));
      setExtMessage(data?.message || "");
      setExtQuotaExceeded(Boolean(data?.quota_exceeded));
      setExtCooldownActive(Boolean(data?.cooldown_active));
      setExtSyncMeta(data?.sync || null);
      setExtCounts(data?.counts || null);
      setExtMatches(Array.isArray(data?.matches) ? data.matches : []);
    } catch (err) {
      setExtError(getApiErrorMessage(err, "Failed to fetch live cricket feed."));
    } finally {
      setExtLoading(false);
    }
  }, [category, scope, format, debouncedQuery]);

  useEffect(() => {
    loadDemoMatches();
    const timer = setInterval(() => loadDemoMatches({ silent: true }), 5000);
    return () => clearInterval(timer);
  }, [loadDemoMatches]);

  useEffect(() => {
    loadRealMatches();
    // Only auto-refresh on live/today tabs, matching the 15-minute backend cache TTL.
    if (category !== "live" && category !== "today") return undefined;
    const timer = setInterval(() => loadRealMatches({ silent: true }), 900000);
    return () => clearInterval(timer);
  }, [loadRealMatches, category]);

  return (
    <div className="space-y-8">
      {/* Hero */}
      <section className="flex flex-col justify-between gap-5 rounded-2xl border border-slate-800/90 bg-gradient-to-br from-[#0f1a30] via-[#0b1222] to-[#08101f] p-6 sm:flex-row sm:items-center sm:p-8">
        <div>
          <span className="inline-flex items-center gap-2 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-3 py-1 text-xs font-semibold text-emerald-300">
            <Radio className="h-3.5 w-3.5 animate-pulse text-emerald-400" aria-hidden="true" />
            Live Match Centre
          </span>
          <h1 className="mt-4 text-3xl font-extrabold tracking-tight text-white sm:text-4xl">
            Krikbuzz <span className="text-emerald-400">Live</span>
          </h1>
          <p className="mt-2 max-w-xl text-sm text-slate-400 sm:text-base">
            International &amp; domestic cricket scores, fixtures, and scorecards — alongside
            our real-time AI-powered demo match.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Link
            to="/match/demo"
            className="inline-flex items-center justify-center rounded-xl bg-emerald-500 px-5 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400"
          >
            Open AI Demo
          </Link>
          <button
            type="button"
            onClick={() => {
              loadDemoMatches({ silent: true });
              loadRealMatches();
            }}
            className="inline-flex items-center justify-center gap-2 rounded-xl border border-slate-700 bg-slate-900/60 px-4 py-2.5 text-xs font-semibold text-slate-200 transition hover:border-slate-500"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Refresh
          </button>
        </div>
      </section>

      {/* Real International & Domestic Cricket */}
      <section aria-label="International and domestic cricket" className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Globe2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            <h2 className="text-sm font-bold uppercase tracking-wider text-slate-200">
              Real Cricket Matches
            </h2>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {CATEGORIES.map((tab) => {
              const count = extConfigured && extCounts ? extCounts[tab.id] : null;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setCategory(tab.id)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                    category === tab.id
                      ? "bg-emerald-500 text-slate-950"
                      : "border border-slate-800 bg-[#0b1222] text-slate-400 hover:text-white"
                  }`}
                >
                  <span>{tab.label}</span>
                  {typeof count === "number" && (
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                        category === tab.id
                          ? "bg-slate-950/20 text-slate-950"
                          : "bg-slate-800 text-slate-300"
                      }`}
                    >
                      {count}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>

        {/* Search & Filters */}
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative min-w-[200px] flex-1">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500"
              aria-hidden="true"
            />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search team, tournament, or venue…"
              className="w-full rounded-xl border border-slate-800 bg-[#0b1222] py-2 pl-9 pr-3 text-xs text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
            />
          </div>
          <select
            aria-label="Filter by scope"
            value={scope}
            onChange={(e) => setScope(e.target.value)}
            className="rounded-xl border border-slate-800 bg-[#0b1222] px-3 py-2 text-xs text-slate-200 focus:border-emerald-500 focus:outline-none"
          >
            <option value="all">All Scopes</option>
            <option value="international">International</option>
            <option value="domestic">Domestic</option>
            <option value="franchise">Franchise</option>
            <option value="unknown">Unknown / Other</option>
          </select>
          <select
            aria-label="Filter by format"
            value={format}
            onChange={(e) => setFormat(e.target.value)}
            className="rounded-xl border border-slate-800 bg-[#0b1222] px-3 py-2 text-xs text-slate-200 focus:border-emerald-500 focus:outline-none"
          >
            <option value="all">All Formats</option>
            <option value="t20">T20</option>
            <option value="odi">ODI</option>
            <option value="test">Test</option>
          </select>
        </div>

        {extLoading && <LoadingSkeleton rows={2} height="h-32" />}
        {!extLoading && extError && (
          <ErrorState title="Could not load real cricket feed" message={extError} onRetry={loadRealMatches} />
        )}
        {!extLoading && !extError && !extConfigured && (
          <div className="rounded-2xl border border-slate-800 bg-[#0b1222] p-5 text-xs text-slate-300">
            <p className="font-semibold text-amber-300">External Cricket API Not Configured</p>
            <p className="mt-1.5 leading-relaxed text-slate-400">
              {extMessage ||
                "Add CRICKET_API_KEY to .env to load live international and domestic matches. Krikbuzz Live never displays fake real-world scores."}
            </p>
          </div>
        )}
        {!extLoading && !extError && (extQuotaExceeded || extCooldownActive) && extMessage && (
          <div className="rounded-2xl border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
            {extMessage}
          </div>
        )}
        {!extLoading && !extError && extConfigured && extSyncMeta && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800/80 bg-[#0b1222]/80 px-3.5 py-2 text-[11px] text-slate-400">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span>
                <strong className="text-slate-300">Coverage:</strong>{" "}
                {extSyncMeta.coverage_complete
                  ? `Synced (${extSyncMeta.series_synced}/${extSyncMeta.series_discovered} series)`
                  : `Partial (${extSyncMeta.series_synced ?? 0}/${extSyncMeta.series_discovered ?? 0} series synced, ${extSyncMeta.series_pending ?? 0} pending)`}
              </span>
              <span>
                <strong className="text-slate-300">Last sync:</strong>{" "}
                {formatSyncTimeIST(extSyncMeta.last_success_at || extSyncMeta.last_sync_at)}
              </span>
            </div>
            {extSyncMeta.sync_paused_reason && (
              <span className="font-medium text-amber-300">
                {extSyncMeta.sync_paused_reason}
              </span>
            )}
          </div>
        )}
        {!extLoading && !extError && extConfigured && !extQuotaExceeded && !extCooldownActive && extMatches.length === 0 && (
          <EmptyState
            title={category === "upcoming" ? "No upcoming fixtures available" : "No matching fixtures"}
            message={
              extMessage ||
              "Try changing the category tab, scope, format, or search query."
            }
          />
        )}
        {!extLoading && !extError && extMatches.length > 0 && (
          <div className="grid gap-4 md:grid-cols-2">
            {extMatches.map((m) => {
              const badgeClass =
                m.status === "live"
                  ? "bg-emerald-500/15 text-emerald-300"
                  : m.status === "upcoming"
                  ? "bg-sky-500/15 text-sky-300"
                  : "bg-slate-800 text-slate-300";

              return (
                <article
                  key={m.id}
                  className="flex flex-col justify-between rounded-2xl border border-slate-800/90 bg-[#0b1222] p-5 transition hover:border-emerald-500/40"
                >
                  <div>
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] font-bold uppercase tracking-wider">
                      <span className={`inline-flex items-center gap-1.5 rounded px-2 py-0.5 ${badgeClass}`}>
                        {m.status === "live" && (
                          <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" aria-hidden="true" />
                        )}
                        {m.status} · {(m.format || "unknown").toUpperCase()}
                      </span>
                      <span className={`rounded px-2 py-0.5 ${scopeBadgeClasses(m.scope)}`}>
                        {m.scope || "unknown"}
                      </span>
                    </div>

                    {m.series && (
                      <p className="mt-2 truncate text-[11px] font-medium text-slate-400">
                        {m.series}
                      </p>
                    )}

                    <h3 className="mt-1 text-sm font-bold text-white">{m.name}</h3>

                    {Array.isArray(m.team_info) && m.team_info.length > 0 && (
                      <div className="mt-2.5 flex flex-wrap gap-2">
                        {m.team_info.map((t, idx) => (
                          <span
                            key={`${t.short_name || t.name}-${idx}`}
                            className="inline-flex items-center gap-1.5 rounded-md border border-slate-800/80 bg-slate-900/60 px-2 py-0.5 text-[11px] font-medium text-slate-200"
                          >
                            {t.img && (
                              <img
                                src={t.img}
                                alt={t.name || t.short_name}
                                className="h-3.5 w-3.5 rounded-sm object-cover"
                                onError={(e) => {
                                  e.currentTarget.style.display = "none";
                                }}
                              />
                            )}
                            {t.short_name || t.name}
                          </span>
                        ))}
                      </div>
                    )}

                    {m.status_text && (
                      <p className="mt-2 text-xs font-medium text-emerald-300">{m.status_text}</p>
                    )}
                    {m.scores?.length > 0 && (
                      <div className="mt-3 space-y-1.5 rounded-xl border border-slate-800/70 bg-slate-900/40 px-3 py-2.5">
                        {m.scores.map((s, idx) => (
                          <div key={idx} className="flex items-center justify-between gap-2 text-xs">
                            <span className="truncate text-slate-400">{s.innings}</span>
                            <span className="shrink-0 font-mono text-slate-100">
                              <strong>{s.runs}/{s.wickets}</strong>{" "}
                              <span className="text-slate-400">({s.overs} ov)</span>
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                  <div className="mt-4 flex items-center justify-between gap-2 border-t border-slate-800/80 pt-3">
                    <span className="truncate text-[11px] text-slate-500">
                      {m.status === "upcoming" ? formatMatchTimeIST(m) : m.venue || formatMatchTimeIST(m)}
                    </span>
                    <Link
                      to={`/live-match/${encodeURIComponent(m.id)}`}
                      className="inline-flex shrink-0 items-center gap-1 text-xs font-semibold text-emerald-400 hover:underline"
                    >
                      Match Details
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </Link>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {/* Preserved AI DEMO Section */}
      <section aria-label="AI Demo Match" className="space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="rounded bg-amber-500/20 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-amber-300">
              DEMO
            </span>
            <h2 className="text-sm font-bold uppercase tracking-wider text-slate-200">
              AI-Powered Live Demo Match
            </h2>
          </div>
          <span className="text-xs text-slate-500">Simulated · Every 3s</span>
        </div>

        {demoLoading && <LoadingSkeleton rows={1} height="h-44" />}
        {!demoLoading && demoError && (
          <ErrorState title="Could not load demo match" message={demoError} onRetry={() => loadDemoMatches()} />
        )}
        {!demoLoading && !demoError && demoMatches.length > 0 && (
          <div className="grid gap-5 md:grid-cols-2">
            {demoMatches.map((match) => (
              <MatchCard key={match.id} match={match} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
