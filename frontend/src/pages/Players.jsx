import { useState } from "react";
import { ArrowRight, Search, Users } from "lucide-react";
import { Link } from "react-router-dom";
import ErrorState from "../components/ErrorState";
import LoadingSkeleton from "../components/LoadingSkeleton";
import { getApiErrorMessage, searchCricketPlayers } from "../services/api";

export default function Players() {
  const [query, setQuery] = useState("");
  const [players, setPlayers] = useState([]);
  const [searched, setSearched] = useState(false);
  const [configured, setConfigured] = useState(true);
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e) => {
    e.preventDefault();
    const q = query.trim();
    if (q.length < 2) {
      setMessage("Enter at least 2 characters to search players.");
      setPlayers([]);
      setSearched(true);
      return;
    }
    setLoading(true);
    setError("");
    setMessage("");
    setSearched(true);
    try {
      const data = await searchCricketPlayers(q);
      setConfigured(Boolean(data?.configured));
      setMessage(data?.message || "");
      setPlayers(Array.isArray(data?.players) ? data.players : []);
    } catch (err) {
      setError(getApiErrorMessage(err, "Failed to search players."));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400 ring-1 ring-emerald-500/30">
            <Users className="h-5 w-5" aria-hidden="true" />
          </span>
          <div>
            <h1 className="text-xl font-bold text-white sm:text-2xl">Player Search</h1>
            <p className="text-xs text-slate-400">
              Search real international &amp; domestic cricket players (cached to protect quota)
            </p>
          </div>
        </div>
      </div>

      <form onSubmit={handleSubmit} className="flex flex-wrap items-center gap-2.5">
        <div className="relative min-w-[220px] flex-1">
          <Search
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500"
            aria-hidden="true"
          />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search player name (e.g., Virat Kohli, Pat Cummins)…"
            className="w-full rounded-xl border border-slate-800 bg-[#0b1222] py-2.5 pl-10 pr-3 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
          />
        </div>
        <button
          type="submit"
          disabled={loading}
          className="rounded-xl bg-emerald-500 px-5 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-60"
        >
          {loading ? "Searching…" : "Search"}
        </button>
      </form>

      {loading && <LoadingSkeleton rows={2} height="h-20" />}
      {!loading && error && (
        <ErrorState title="Player search failed" message={error} onRetry={handleSubmit} />
      )}
      {!loading && !error && !configured && (
        <div className="rounded-2xl border border-amber-500/35 bg-amber-500/10 p-5 text-xs text-amber-100">
          {message || "Add CRICKET_API_KEY to .env to search real cricket players."}
        </div>
      )}
      {!loading && !error && configured && searched && players.length === 0 && (
        <div className="rounded-2xl border border-slate-800 bg-[#0b1222] p-8 text-center text-xs text-slate-400">
          {message || `No players found matching "${query}".`}
        </div>
      )}
      {!loading && !error && players.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {players.map((p) => (
            <Link
              key={p.id}
              to={`/player/${encodeURIComponent(p.id)}`}
              className="flex items-center justify-between rounded-2xl border border-slate-800/90 bg-[#0b1222] p-4 transition hover:border-emerald-500/40"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-bold text-white">{p.name}</p>
                <p className="mt-0.5 truncate text-xs text-slate-400">
                  {p.country || "Country unavailable"}
                </p>
              </div>
              <ArrowRight className="h-4 w-4 shrink-0 text-emerald-400" aria-hidden="true" />
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
