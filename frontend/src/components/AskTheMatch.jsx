import { useState } from "react";
import { Bot, Send, Sparkles } from "lucide-react";
import { askMatchQuestion, getApiErrorMessage } from "../services/api";

const SUGGESTIONS = [
  "What is the current score?",
  "How many wickets have fallen?",
  "What happened in the last over?",
  "What is the current run rate?",
  "Who is the top scorer?",
];

export default function AskTheMatch({ matchId }) {
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState([]);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");

  const submitQuestion = async (rawQuestion) => {
    const q = (rawQuestion ?? question).trim();
    if (!q || asking || !matchId) return;

    setError("");
    setAsking(true);
    try {
      const data = await askMatchQuestion(matchId, q);
      setHistory((prev) => [
        ...prev,
        {
          id: `${Date.now()}-${prev.length}`,
          question: q,
          answer: data?.answer || "No answer returned.",
        },
      ]);
      setQuestion("");
    } catch (err) {
      setError(getApiErrorMessage(err, "Unable to answer right now."));
    } finally {
      setAsking(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    submitQuestion(question);
  };

  return (
    <section
      aria-label="Ask the Match AI Assistant"
      className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1222]"
    >
      <div className="flex items-center justify-between border-b border-slate-800/80 px-5 py-3.5">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-emerald-400" aria-hidden="true" />
          <h2 className="text-xs font-bold uppercase tracking-wider text-emerald-400">
            Ask the Match
          </h2>
        </div>
        <span className="rounded bg-emerald-500/10 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
          DB-Grounded AI
        </span>
      </div>

      <div className="space-y-4 p-4">
        <div className="flex flex-wrap gap-1.5">
          {SUGGESTIONS.map((s) => (
            <button
              key={s}
              type="button"
              disabled={asking}
              onClick={() => submitQuestion(s)}
              className="rounded-lg border border-slate-700/80 bg-slate-900/60 px-2.5 py-1 text-[11px] text-slate-300 transition hover:border-emerald-500/40 hover:text-emerald-300 disabled:opacity-50"
            >
              {s}
            </button>
          ))}
        </div>

        {history.length > 0 && (
          <div className="max-h-60 space-y-3 overflow-y-auto pr-1">
            {history.map((item) => (
              <div key={item.id} className="space-y-1.5">
                <p className="text-right text-xs font-medium text-emerald-300">
                  {item.question}
                </p>
                <div className="flex items-start gap-2 rounded-xl border border-slate-800 bg-slate-900/70 p-3 text-xs leading-relaxed text-slate-200">
                  <Bot className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" aria-hidden="true" />
                  <span>{item.answer}</span>
                </div>
              </div>
            ))}
          </div>
        )}

        {asking && (
          <p className="text-xs italic text-slate-400" aria-live="polite">
            Querying verified match facts…
          </p>
        )}

        {error && (
          <div
            role="alert"
            className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="flex items-center gap-2">
          <label htmlFor={`ask-input-${matchId}`} className="sr-only">
            Ask a question about this match
          </label>
          <input
            id={`ask-input-${matchId}`}
            type="text"
            value={question}
            maxLength={300}
            onChange={(e) => {
              setQuestion(e.target.value);
              if (error) setError("");
            }}
            placeholder="Ask about score, wickets, last over…"
            className="min-w-0 flex-1 rounded-xl border border-slate-700 bg-slate-900/70 px-3.5 py-2 text-xs text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/30"
          />
          <button
            type="submit"
            disabled={!question.trim() || asking}
            aria-label="Send question"
            className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-bold text-slate-950 transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Ask</span>
          </button>
        </form>
      </div>
    </section>
  );
}
