import { useCallback, useEffect, useState } from "react";
import { ExternalLink, Newspaper, RefreshCw, Search } from "lucide-react";
import ErrorState from "../components/ErrorState";
import LoadingSkeleton from "../components/LoadingSkeleton";
import { fetchCricketNews, getApiErrorMessage } from "../services/api";

export default function News() {
  const [articles, setArticles] = useState([]);
  const [configured, setConfigured] = useState(true);
  const [message, setMessage] = useState("");
  const [query, setQuery] = useState("cricket");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadNews = useCallback(async (search = query) => {
    setLoading(true);
    setError("");
    try {
      const data = await fetchCricketNews({ q: search || "cricket", pageSize: 12 });
      setConfigured(Boolean(data?.configured));
      setMessage(data?.message || "");
      setArticles(Array.isArray(data?.articles) ? data.articles : []);
    } catch (err) {
      setError(getApiErrorMessage(err, "Unable to fetch cricket news."));
    } finally {
      setLoading(false);
    }
  }, [query]);

  useEffect(() => {
    loadNews("cricket");
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const handleSubmit = (e) => {
    e.preventDefault();
    loadNews(query);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400 ring-1 ring-emerald-500/30">
            <Newspaper className="h-5 w-5" aria-hidden="true" />
          </span>
          <div>
            <h1 className="text-xl font-bold text-white sm:text-2xl">Cricket News</h1>
            <p className="text-xs text-slate-400">
              Latest updates from an authorized cricket news provider
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="flex items-center gap-2">
          <div className="relative">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500"
              aria-hidden="true"
            />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search news…"
              className="rounded-xl border border-slate-700 bg-slate-900/70 py-2 pl-9 pr-3 text-xs text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
            />
          </div>
          <button
            type="submit"
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Load
          </button>
        </form>
      </div>

      {loading && <LoadingSkeleton rows={3} height="h-28" />}

      {!loading && error && (
        <ErrorState title="Could not load cricket news" message={error} onRetry={() => loadNews(query)} />
      )}

      {!loading && !error && !configured && (
        <div className="rounded-2xl border border-amber-500/35 bg-amber-500/10 p-6">
          <h2 className="text-sm font-bold text-amber-200">News Provider Not Configured</h2>
          <p className="mt-2 text-xs leading-relaxed text-amber-100/90">
            {message || "Add NEWS_API_KEY to .env to display real cricket news headlines."}
          </p>
          <p className="mt-3 text-[11px] text-amber-200/80">
            Krikbuzz Live never fabricates news headlines. Once you set{" "}
            <code className="rounded bg-slate-900/60 px-1.5 py-0.5 text-emerald-300">NEWS_API_KEY</code>{" "}
            and restart the backend, authorized articles will appear here automatically.
          </p>
        </div>
      )}

      {!loading && !error && configured && articles.length === 0 && (
        <div className="rounded-2xl border border-slate-800 bg-[#0b1222] p-10 text-center text-xs text-slate-400">
          No news articles found for &ldquo;{query}&rdquo;.
        </div>
      )}

      {!loading && !error && articles.length > 0 && (
        <div className="grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {articles.map((article) => (
            <article
              key={article.url}
              className="flex flex-col overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1222] transition hover:border-emerald-500/40"
            >
              {article.image_url && (
                <img
                  src={article.image_url}
                  alt={article.title}
                  className="h-40 w-full object-cover"
                  loading="lazy"
                />
              )}
              <div className="flex flex-1 flex-col justify-between p-4">
                <div>
                  <div className="flex items-center justify-between gap-2 text-[10px] font-semibold uppercase tracking-wider text-emerald-400">
                    <span className="truncate">{article.source}</span>
                    {article.published_at && (
                      <span className="shrink-0 text-slate-500">
                        {new Date(article.published_at).toLocaleDateString()}
                      </span>
                    )}
                  </div>
                  <h2 className="mt-2 text-sm font-bold leading-snug text-white">
                    {article.title}
                  </h2>
                  {article.description && (
                    <p className="mt-2 line-clamp-3 text-xs text-slate-400">
                      {article.description}
                    </p>
                  )}
                </div>
                <a
                  href={article.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-4 inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-400 hover:underline"
                >
                  Read original article
                  <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                </a>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
