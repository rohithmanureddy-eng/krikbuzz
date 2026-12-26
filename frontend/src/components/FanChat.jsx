import { useCallback, useEffect, useRef, useState } from "react";
import { MessageSquare, Send, ShieldAlert } from "lucide-react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { fetchChatMessages, getApiErrorMessage, sendChatMessage } from "../services/api";

const MAX_LENGTH = 500;

function mergeMessagesById(existing, incoming) {
  const map = new Map();
  for (const m of existing) {
    map.set(m.id, m);
  }
  for (const m of incoming) {
    if (m && m.id !== undefined && m.id !== null) {
      map.set(m.id, m);
    }
  }
  return Array.from(map.values()).sort((a, b) => a.id - b.id);
}

function formatTime(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export default function FanChat({ matchId, incomingMessage = null }) {
  const { user, isAuthenticated } = useAuth();
  const [messages, setMessages] = useState([]);
  const [text, setText] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [sendError, setSendError] = useState("");
  const [sending, setSending] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [nextBefore, setNextBefore] = useState(null);
  const [loadingOlder, setLoadingOlder] = useState(false);

  const listRef = useRef(null);

  const scrollToBottom = useCallback(() => {
    const el = listRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, []);

  const loadHistory = useCallback(async () => {
    if (!matchId) return;
    setLoading(true);
    setLoadError("");
    try {
      const data = await fetchChatMessages(matchId, { limit: 50 });
      const items = Array.isArray(data?.messages) ? data.messages : [];
      setMessages(items);
      setHasMore(Boolean(data?.has_more));
      setNextBefore(data?.next_before ?? null);
      requestAnimationFrame(scrollToBottom);
    } catch (err) {
      setLoadError(getApiErrorMessage(err, "Unable to load fan chat."));
    } finally {
      setLoading(false);
    }
  }, [matchId, scrollToBottom]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  // Append live WebSocket chat events with deduplication by message ID.
  useEffect(() => {
    if (!incomingMessage || incomingMessage.match_id !== matchId) return;
    setMessages((prev) => mergeMessagesById(prev, [incomingMessage]));
    requestAnimationFrame(scrollToBottom);
  }, [incomingMessage, matchId, scrollToBottom]);

  const handleLoadOlder = async () => {
    if (!hasMore || !nextBefore || loadingOlder) return;
    setLoadingOlder(true);
    try {
      const data = await fetchChatMessages(matchId, {
        limit: 50,
        before: nextBefore,
      });
      const older = Array.isArray(data?.messages) ? data.messages : [];
      setMessages((prev) => mergeMessagesById(older, prev));
      setHasMore(Boolean(data?.has_more));
      setNextBefore(data?.next_before ?? null);
    } catch (err) {
      setLoadError(getApiErrorMessage(err, "Failed to load older messages."));
    } finally {
      setLoadingOlder(false);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const trimmed = text.trim();
    if (!trimmed || sending || !isAuthenticated) return;

    setSendError("");
    setSending(true);
    try {
      const created = await sendChatMessage(matchId, trimmed);
      setMessages((prev) => mergeMessagesById(prev, [created]));
      setText("");
      requestAnimationFrame(scrollToBottom);
    } catch (err) {
      // Clear input ONLY on success so user can edit rejected/rate-limited text.
      setSendError(getApiErrorMessage(err, "Could not send message."));
    } finally {
      setSending(false);
    }
  };

  return (
    <section
      aria-label="Fan chat"
      className="flex flex-col overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1222]"
    >
      <div className="flex items-center justify-between border-b border-slate-800/80 px-5 py-3.5">
        <div className="flex items-center gap-2">
          <MessageSquare className="h-4 w-4 text-emerald-400" aria-hidden="true" />
          <h2 className="text-xs font-bold uppercase tracking-wider text-emerald-400">
            Fan Chat
          </h2>
        </div>
        <span className="text-[10px] font-medium text-slate-400">
          AI Moderated · 5 msgs / 10s
        </span>
      </div>

      {/* Messages List */}
      <div
        ref={listRef}
        className="max-h-80 min-h-[200px] space-y-2.5 overflow-y-auto px-4 py-4"
      >
        {hasMore && !loading && (
          <div className="pb-1 text-center">
            <button
              type="button"
              onClick={handleLoadOlder}
              disabled={loadingOlder}
              className="rounded-lg border border-slate-700 bg-slate-900/60 px-3 py-1 text-[11px] font-medium text-slate-300 transition hover:border-slate-500 disabled:opacity-50"
            >
              {loadingOlder ? "Loading…" : "Load older messages"}
            </button>
          </div>
        )}

        {loading && (
          <div className="space-y-2.5" aria-busy="true" aria-label="Loading chat messages">
            {[0, 1, 2].map((i) => (
              <div
                key={i}
                className="h-12 animate-pulse rounded-xl border border-slate-800/70 bg-slate-900/60"
              />
            ))}
          </div>
        )}

        {!loading && loadError && (
          <div role="alert" className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-4 text-center">
            <p className="text-xs text-rose-200">{loadError}</p>
            <button
              type="button"
              onClick={loadHistory}
              className="mt-2 rounded-lg bg-rose-500/20 px-3 py-1 text-xs font-semibold text-white hover:bg-rose-500/30"
            >
              Retry
            </button>
          </div>
        )}

        {!loading && !loadError && messages.length === 0 && (
          <p className="py-10 text-center text-xs text-slate-500">
            No messages yet. Kick off the match banter!
          </p>
        )}

        {!loading &&
          !loadError &&
          messages.map((msg) => {
            const isMine = user && user.id === msg.user_id;
            return (
              <div
                key={msg.id}
                className={`flex flex-col ${isMine ? "items-end" : "items-start"}`}
              >
                <div
                  className={[
                    "max-w-[85%] rounded-2xl border px-3.5 py-2 text-xs",
                    isMine
                      ? "border-emerald-500/40 bg-emerald-500/15 text-slate-100"
                      : "border-slate-800 bg-slate-900/70 text-slate-200",
                  ].join(" ")}
                >
                  <div className="mb-0.5 flex items-center justify-between gap-3">
                    <span
                      className={`text-[10px] font-bold ${
                        isMine ? "text-emerald-300" : "text-slate-400"
                      }`}
                    >
                      {isMine ? "You" : msg.sender_name}
                    </span>
                    <span className="font-mono text-[10px] text-slate-500">
                      {formatTime(msg.created_at)}
                    </span>
                  </div>
                  <p className="break-words leading-relaxed">{msg.text}</p>
                </div>
              </div>
            );
          })}
      </div>

      {/* Composer */}
      <div className="border-t border-slate-800/80 bg-[#080e1b]/80 p-3.5">
        {sendError && (
          <div
            role="alert"
            className="mb-2.5 flex items-start gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200"
          >
            <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-400" aria-hidden="true" />
            <span>{sendError}</span>
          </div>
        )}

        {isAuthenticated ? (
          <form onSubmit={handleSubmit} className="flex items-center gap-2">
            <label htmlFor={`chat-input-${matchId}`} className="sr-only">
              Chat message
            </label>
            <input
              id={`chat-input-${matchId}`}
              type="text"
              value={text}
              maxLength={MAX_LENGTH}
              onChange={(e) => {
                setText(e.target.value);
                if (sendError) setSendError("");
              }}
              placeholder="Share your take on the match…"
              className="min-w-0 flex-1 rounded-xl border border-slate-700 bg-slate-900/70 px-3.5 py-2 text-xs text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/30"
            />
            <button
              type="submit"
              disabled={!text.trim() || sending}
              aria-label="Send chat message"
              className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-bold text-slate-950 transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{sending ? "Sending" : "Send"}</span>
            </button>
          </form>
        ) : (
          <div className="flex items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/60 px-3.5 py-2.5 text-xs text-slate-300">
            <span>Sign in to join the live fan chat.</span>
            <Link
              to="/login"
              className="shrink-0 rounded-lg bg-emerald-500 px-3 py-1 font-semibold text-slate-950 transition hover:bg-emerald-400"
            >
              Sign in
            </Link>
          </div>
        )}
      </div>
    </section>
  );
}
