import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Calendar, MapPin, Users } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import ErrorState from "../components/ErrorState";
import LoadingSkeleton from "../components/LoadingSkeleton";
import {
  fetchExternalMatchDetail,
  fetchExternalMatchSquad,
  getApiErrorMessage,
} from "../services/api";

function PlayerLink({ id, name }) {
  const label = name || "Unknown Player";
  if (!id) {
    return <span className="font-medium text-white">{label}</span>;
  }
  return (
    <Link
      to={`/player/${encodeURIComponent(id)}`}
      className="font-medium text-emerald-300 transition hover:text-emerald-200 hover:underline"
    >
      {label}
    </Link>
  );
}

function formatExtras(extras) {
  if (!extras || typeof extras !== "object") return null;
  const parts = [];
  if (extras.b != null) parts.push(`b ${extras.b}`);
  if (extras.lb != null) parts.push(`lb ${extras.lb}`);
  if (extras.w != null) parts.push(`w ${extras.w}`);
  if (extras.nb != null) parts.push(`nb ${extras.nb}`);
  if (extras.p != null) parts.push(`p ${extras.p}`);
  const total = extras.r ?? extras.total;
  if (total == null && parts.length === 0) return null;
  return `${total ?? 0}${parts.length ? ` (${parts.join(", ")})` : ""}`;
}

function formatTotals(totals) {
  if (!totals || typeof totals !== "object") return null;
  const runs = totals.R ?? totals.r;
  const wkts = totals.W ?? totals.w;
  const overs = totals.O ?? totals.o;
  if (runs == null && wkts == null) return null;
  return `${runs ?? 0}/${wkts ?? 0}${overs != null ? ` (${overs} ov)` : ""}`;
}

function statusBadgeClasses(status) {
  const s = (status || "").toLowerCase();
  if (s === "live") {
    return "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
  }
  if (s === "upcoming") {
    return "border-sky-500/40 bg-sky-500/15 text-sky-300";
  }
  return "border-slate-600/60 bg-slate-800/70 text-slate-300";
}

function scopeBadgeClasses(scope) {
  if (scope === "franchise") return "border-fuchsia-500/40 bg-fuchsia-500/15 text-fuchsia-300";
  if (scope === "domestic") return "border-amber-500/40 bg-amber-500/15 text-amber-300";
  if (scope === "international") return "border-indigo-500/40 bg-indigo-500/15 text-indigo-300";
  return "border-slate-700/80 bg-slate-900/70 text-slate-300";
}

function renderDismissal(b) {
  const text = b["dismissal-text"] || b.dismissal;
  const linkedBowler = b.bowler?.id ? b.bowler : null;
  const linkedCatcher = b.catcher?.id ? b.catcher : null;
  if (!text && !linkedBowler && !linkedCatcher) return "—";
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1 gap-y-0.5">
      <span>{text || b.dismissal || "out"}</span>
      {linkedCatcher && (
        <span className="text-[10px] text-slate-500">
          (c <PlayerLink id={linkedCatcher.id} name={linkedCatcher.name} />)
        </span>
      )}
      {linkedBowler && (
        <span className="text-[10px] text-slate-500">
          (b <PlayerLink id={linkedBowler.id} name={linkedBowler.name} />)
        </span>
      )}
    </span>
  );
}

export default function ExternalMatch() {
  const { externalId } = useParams();
  const [payload, setPayload] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [squadData, setSquadData] = useState(null);
  const [squadLoading, setSquadLoading] = useState(false);
  const [squadError, setSquadError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await fetchExternalMatchDetail(externalId);
      setPayload(data);
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not load match scorecard."));
    } finally {
      setLoading(false);
    }
  }, [externalId]);

  useEffect(() => {
    setSquadData(null);
    setSquadError("");
    load();
  }, [load]);

  const handleLoadSquad = async () => {
    setSquadLoading(true);
    setSquadError("");
    try {
      const data = await fetchExternalMatchSquad(externalId);
      setSquadData(data);
    } catch (err) {
      setSquadError(getApiErrorMessage(err, "Could not load Playing XI / squad."));
    } finally {
      setSquadLoading(false);
    }
  };

  const match = payload?.match;
  const scorecard = Array.isArray(payload?.scorecard) ? payload.scorecard : [];
  const scorecardAvailable =
    typeof payload?.scorecard_available === "boolean"
      ? payload.scorecard_available
      : scorecard.some(
          (inn) =>
            (Array.isArray(inn?.batting) && inn.batting.length > 0) ||
            (Array.isArray(inn?.bowling) && inn.bowling.length > 0)
        );

  return (
    <div className="space-y-6">
      <Link
        to="/"
        className="inline-flex items-center gap-2 text-xs font-semibold text-slate-400 transition hover:text-emerald-400"
      >
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
        Back to Match Centre
      </Link>

      {loading && <LoadingSkeleton rows={3} height="h-28" />}
      {!loading && error && (
        <ErrorState title="Match detail unavailable" message={error} onRetry={load} />
      )}

      {!loading && !error && !match && (
        <div className="rounded-2xl border border-amber-500/35 bg-amber-500/10 p-6 text-xs text-amber-100">
          <p className="font-bold text-amber-200">
            {payload?.configured === false
              ? "External Cricket API Not Configured"
              : "Match Scorecard Unavailable"}
          </p>
          <p className="mt-1.5 leading-relaxed">
            {payload?.message || "No match data was returned by the configured provider."}
          </p>
        </div>
      )}

      {!loading && !error && match && (
        <>
          {(payload?.quota_exceeded || payload?.stale) && payload?.message && (
            <div className="rounded-2xl border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
              {payload.message}
            </div>
          )}

          <section className="rounded-2xl border border-slate-800/90 bg-gradient-to-br from-[#0f1a30] to-[#0b1222] p-5 sm:p-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-0.5 text-[11px] font-bold uppercase tracking-wider ${statusBadgeClasses(match.status)}`}
                >
                  {match.status === "live" && (
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" aria-hidden="true" />
                  )}
                  {match.status} · {(match.format || "unknown").toUpperCase()}
                </span>
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${scopeBadgeClasses(match.scope)}`}
                >
                  {match.scope || "unknown"}
                </span>
              </div>
              {match.series && (
                <span className="text-xs font-medium text-slate-400">
                  {match.series}
                </span>
              )}
            </div>
            <h1 className="mt-3 text-xl font-bold text-white sm:text-2xl">{match.name}</h1>
            {Array.isArray(match.team_info) && match.team_info.length > 0 && (
              <div className="mt-3 flex flex-wrap gap-2">
                {match.team_info.map((t, idx) => (
                  <span
                    key={`${t.short_name || t.name}-${idx}`}
                    className="inline-flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/60 px-2.5 py-1 text-xs text-slate-200"
                  >
                    {t.img && (
                      <img
                        src={t.img}
                        alt={t.name || t.short_name}
                        className="h-4 w-4 rounded-sm object-cover"
                        onError={(e) => {
                          e.currentTarget.style.display = "none";
                        }}
                      />
                    )}
                    <span className="font-semibold">{t.short_name || t.name}</span>
                    {t.short_name && t.name && t.short_name !== t.name && (
                      <span className="hidden text-slate-400 sm:inline">{t.name}</span>
                    )}
                  </span>
                ))}
              </div>
            )}
            {match.status_text && (
              <p className="mt-2.5 text-sm font-medium text-emerald-300">
                {match.status_text}
              </p>
            )}
            <div className="mt-4 flex flex-wrap gap-4 text-xs text-slate-400">
              {match.venue && (
                <span className="inline-flex items-center gap-1.5">
                  <MapPin className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  {match.venue}
                </span>
              )}
              {match.date && (
                <span className="inline-flex items-center gap-1.5">
                  <Calendar className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  {match.date}
                </span>
              )}
            </div>

            {match.scores?.length > 0 && (
              <div className="mt-5 grid gap-3 sm:grid-cols-2">
                {match.scores.map((s, idx) => (
                  <div
                    key={idx}
                    className="rounded-xl border border-slate-800 bg-slate-900/60 px-4 py-3"
                  >
                    <p className="text-xs text-slate-400">{s.innings}</p>
                    <p className="mt-1 font-mono text-xl font-extrabold text-white">
                      {s.runs}/{s.wickets}{" "}
                      <span className="text-sm font-medium text-slate-400">
                        ({s.overs} ov)
                      </span>
                    </p>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Playing XI / Squad (loaded on demand to protect provider quota) */}
          <section className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1222]">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 px-5 py-3">
              <div className="flex items-center gap-2">
                <Users className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                <h2 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                  Playing XI &amp; Squads
                </h2>
              </div>
              {!squadData && (
                <button
                  type="button"
                  onClick={handleLoadSquad}
                  disabled={squadLoading}
                  className="rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-[11px] font-semibold text-emerald-300 transition hover:bg-emerald-500/25 disabled:opacity-60"
                >
                  {squadLoading ? "Loading squads…" : "Load Playing XI (uses API quota)"}
                </button>
              )}
            </div>
            <div className="p-5 text-xs">
              {squadError && (
                <p className="text-rose-300">{squadError}</p>
              )}
              {!squadData && !squadLoading && !squadError && (
                <p className="text-slate-400">
                  Squad data is fetched on demand to protect your daily CricketData.org API quota.
                  Click <strong className="text-slate-200">Load Playing XI</strong> to retrieve team squads.
                </p>
              )}
              {squadData && !squadData.available && (
                <p className="text-slate-400">
                  {squadData.message ||
                    "Playing XI / squad is not yet available from the provider for this match."}
                </p>
              )}
              {squadData?.available && (
                <div className="grid gap-5 md:grid-cols-2">
                  {squadData.squads.map((team, tidx) => (
                    <div
                      key={tidx}
                      className="rounded-xl border border-slate-800/80 bg-slate-900/40 p-4"
                    >
                      <h3 className="text-sm font-bold text-white">{team.team_name}</h3>
                      <ul className="mt-3 divide-y divide-slate-800/60">
                        {team.players.map((p, pidx) => (
                          <li
                            key={p.id || `${tidx}-${pidx}`}
                            className="flex items-center justify-between gap-2 py-2"
                          >
                            <PlayerLink id={p.id} name={p.name} />
                            <span className="text-[11px] text-slate-400">
                              {p.role || ""}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </section>

          {/* Scorecard */}
          {scorecardAvailable && scorecard.length > 0 ? (
            <div className="space-y-4">
              {scorecard.map((inn, idx) => {
                const extrasText = formatExtras(inn.extras);
                const totalsText = formatTotals(inn.totals);
                const fow = Array.isArray(inn.fallOfWickets)
                  ? inn.fallOfWickets
                  : Array.isArray(inn.fow)
                  ? inn.fow
                  : [];

                return (
                  <section
                    key={idx}
                    className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1222]"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 px-5 py-3">
                      <h2 className="text-xs font-bold uppercase tracking-wider text-emerald-400">
                        {inn.inning || `Innings ${idx + 1}`}
                      </h2>
                      {totalsText && (
                        <span className="font-mono text-xs font-bold text-white">
                          Total: {totalsText}
                        </span>
                      )}
                    </div>

                    <div className="space-y-5 overflow-x-auto p-4 text-xs text-slate-300">
                      {Array.isArray(inn.batting) && inn.batting.length > 0 ? (
                        <table className="w-full min-w-[460px] text-left">
                          <thead className="text-[11px] uppercase text-slate-400">
                            <tr>
                              <th className="py-2 pr-3">Batter</th>
                              <th className="px-2 py-2">Dismissal</th>
                              <th className="px-2 py-2 text-right">R</th>
                              <th className="px-2 py-2 text-right">B</th>
                              <th className="px-2 py-2 text-right">4s</th>
                              <th className="px-2 py-2 text-right">6s</th>
                              <th className="py-2 pl-2 text-right">SR</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-800/60">
                            {inn.batting.map((b, bi) => (
                              <tr key={b.batsman?.id || bi}>
                                <td className="py-2 pr-3">
                                  <PlayerLink id={b.batsman?.id} name={b.batsman?.name} />
                                </td>
                                <td className="px-2 py-2 text-[11px] text-slate-400">
                                  {renderDismissal(b)}
                                </td>
                                <td className="px-2 py-2 text-right font-mono font-bold text-white">
                                  {b.r}
                                </td>
                                <td className="px-2 py-2 text-right font-mono">{b.b}</td>
                                <td className="px-2 py-2 text-right font-mono text-sky-300">
                                  {b["4s"]}
                                </td>
                                <td className="px-2 py-2 text-right font-mono text-emerald-300">
                                  {b["6s"]}
                                </td>
                                <td className="py-2 pl-2 text-right font-mono">{b.sr}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      ) : (
                        <p className="text-slate-500">
                          Detailed batting scorecard not yet published by provider.
                        </p>
                      )}

                      {(extrasText || totalsText) && (
                        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800/80 bg-slate-900/40 px-4 py-2.5 text-[11px]">
                          {extrasText && (
                            <span className="text-slate-300">
                              <strong className="text-slate-200">Extras:</strong> {extrasText}
                            </span>
                          )}
                          {totalsText && (
                            <span className="font-mono text-white">
                              <strong>Total:</strong> {totalsText}
                            </span>
                          )}
                        </div>
                      )}

                      {Array.isArray(inn.bowling) && inn.bowling.length > 0 && (
                        <table className="w-full min-w-[380px] border-t border-slate-800/80 pt-3 text-left">
                          <thead className="text-[11px] uppercase text-slate-400">
                            <tr>
                              <th className="py-2 pr-3">Bowler</th>
                              <th className="px-2 py-2 text-right">O</th>
                              <th className="px-2 py-2 text-right">M</th>
                              <th className="px-2 py-2 text-right">R</th>
                              <th className="px-2 py-2 text-right">W</th>
                              <th className="py-2 pl-2 text-right">ECO</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-800/60">
                            {inn.bowling.map((bw, bwi) => (
                              <tr key={bw.bowler?.id || bwi}>
                                <td className="py-2 pr-3">
                                  <PlayerLink id={bw.bowler?.id} name={bw.bowler?.name} />
                                </td>
                                <td className="px-2 py-2 text-right font-mono">{bw.o}</td>
                                <td className="px-2 py-2 text-right font-mono">{bw.m}</td>
                                <td className="px-2 py-2 text-right font-mono">{bw.r}</td>
                                <td className="px-2 py-2 text-right font-mono font-bold text-emerald-300">
                                  {bw.w}
                                </td>
                                <td className="py-2 pl-2 text-right font-mono">{bw.eco}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      )}

                      {fow.length > 0 && (
                        <div className="rounded-xl border border-slate-800/80 bg-slate-900/40 px-4 py-2.5 text-[11px] text-slate-300">
                          <strong className="text-slate-200">Fall of wickets:</strong>{" "}
                          <span className="inline-flex flex-wrap gap-x-2 gap-y-1">
                            {fow.map((w, wi) => {
                              if (typeof w === "string") {
                                return (
                                  <span key={wi}>
                                    {w}
                                    {wi < fow.length - 1 ? "," : ""}
                                  </span>
                                );
                              }
                              const batterName = w.batsman?.name || w.player || "";
                              const batterId = w.batsman?.id || w.player_id || null;
                              return (
                                <span key={wi} className="inline-flex items-center gap-1">
                                  {w.score && <strong className="font-mono text-white">{w.score}</strong>}
                                  <span>
                                    (<PlayerLink id={batterId} name={batterName || "Batter"} />
                                    {w.over ? `, ${w.over} ov` : ""})
                                  </span>
                                  {wi < fow.length - 1 ? "," : ""}
                                </span>
                              );
                            })}
                          </span>
                        </div>
                      )}
                    </div>
                  </section>
                );
              })}
            </div>
          ) : (
            <div className="rounded-2xl border border-amber-500/35 bg-amber-500/10 p-5 text-xs text-amber-100">
              <p className="font-bold text-amber-200">Detailed Scorecard Unavailable</p>
              <p className="mt-1.5 leading-relaxed text-amber-100/90">
                {payload?.message ||
                  "Detailed batting, bowling, extras, and fall of wickets data is not published by CricketData.org for this match yet."}
              </p>
            </div>
          )}
        </>
      )}
    </div>
  );
}
