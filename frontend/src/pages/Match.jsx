import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, Play, RefreshCw } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import AskTheMatch from "../components/AskTheMatch";
import BallFeed from "../components/BallFeed";
import ErrorState from "../components/ErrorState";
import FanChat from "../components/FanChat";
import Leaderboard from "../components/Leaderboard";
import LoadingSkeleton from "../components/LoadingSkeleton";
import PredictionCard from "../components/PredictionCard";
import Scoreboard from "../components/Scoreboard";
import { useAuth } from "../context/AuthContext";
import {
  fetchMatchBalls,
  fetchMatchCommentary,
  fetchMatchScoreboard,
  getApiErrorMessage,
  simulateMatch,
} from "../services/api";
import { MatchWebSocketClient } from "../services/websocket";

function mergeBallsOrdered(existing, incoming) {
  const map = new Map();
  for (const ball of existing) {
    map.set(ball.seq, ball);
  }
  for (const ball of incoming) {
    if (Number.isFinite(Number(ball?.seq))) {
      map.set(Number(ball.seq), ball);
    }
  }
  return Array.from(map.values()).sort((a, b) => b.seq - a.seq);
}

const RECENT_BALLS = 300;

export default function Match() {
  const { id = "demo" } = useParams();
  const { isAdmin } = useAuth();

  const [scoreboard, setScoreboard] = useState(null);
  const [balls, setBalls] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [streamError, setStreamError] = useState("");
  const [connectionStatus, setConnectionStatus] = useState("reconnecting");
  const [simulating, setSimulating] = useState(false);
  const [lockedOverKey, setLockedOverKey] = useState("");
  const [leaderboardRefreshKey, setLeaderboardRefreshKey] = useState(0);
  const [incomingChatMessage, setIncomingChatMessage] = useState(null);

  const wsRef = useRef(null);
  const lastSeqRef = useRef(0);

  const refreshScoreboard = useCallback(async () => {
    try {
      const board = await fetchMatchScoreboard(id);
      setScoreboard(board);
      if (board.latest_seq > lastSeqRef.current) {
        lastSeqRef.current = board.latest_seq;
      }
    } catch {
      // Non-fatal during live WS ticks; initial loader handles hard errors.
    }
  }, [id]);

  const loadInitialMatch = useCallback(async () => {
    setLoading(true);
    setError("");
    setStreamError("");
    try {
      const board = await fetchMatchScoreboard(id);
      // Load recent deliveries only; a long-running match has unbounded history.
      const since = Math.max(0, (Number(board?.latest_seq) || 0) - RECENT_BALLS);
      const [ballData, commData] = await Promise.all([
        fetchMatchBalls(id, since),
        fetchMatchCommentary(id, since).catch(() => ({ commentary: [] })),
      ]);
      const initialBalls = Array.isArray(ballData?.balls) ? ballData.balls : [];
      const commBySeq = new Map(
        (Array.isArray(commData?.commentary) ? commData.commentary : []).map((c) => [
          c.seq,
          c.text,
        ])
      );
      const hydratedBalls = initialBalls.map((b) =>
        commBySeq.has(b.seq) ? { ...b, commentary: commBySeq.get(b.seq) } : b
      );
      const maxSeq = hydratedBalls.reduce((max, b) => Math.max(max, Number(b.seq) || 0), 0);
      lastSeqRef.current = Math.max(maxSeq, Number(board?.latest_seq) || 0);

      setScoreboard(board);
      setBalls(mergeBallsOrdered([], hydratedBalls));
      setLoading(false);
    } catch (err) {
      setError(getApiErrorMessage(err, `Failed to load match '${id}'.`));
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    let active = true;
    loadInitialMatch().then(() => {
      if (!active) return;
    });
    return () => {
      active = false;
    };
  }, [loadInitialMatch]);

  useEffect(() => {
    if (loading || error) return undefined;

    const client = new MatchWebSocketClient({
      matchId: id,
      initialSince: lastSeqRef.current,
      onStatusChange: (nextStatus) => setConnectionStatus(nextStatus),
      onError: (err) => setStreamError(err?.message || "Real-time connection issue."),
      onEvent: (event) => {
        if (event.type === "ball") {
          setStreamError("");
          const seq = Number(event.seq);
          if (seq > lastSeqRef.current) {
            lastSeqRef.current = seq;
          }
          setBalls((prev) => mergeBallsOrdered(prev, [event]));
          refreshScoreboard();
        } else if (event.type === "prediction_locked") {
          setLockedOverKey(`${event.innings}-${event.over}`);
        } else if (
          event.type === "over_completed" ||
          event.type === "prediction_scored" ||
          event.type === "leaderboard_updated"
        ) {
          setLeaderboardRefreshKey((k) => k + 1);
          refreshScoreboard();
        } else if (event.type === "commentary") {
          const targetSeq = Number(event.seq);
          setBalls((prev) =>
            prev.map((b) =>
              b.seq === targetSeq ? { ...b, commentary: event.text } : b
            )
          );
        } else if (event.type === "chat") {
          setIncomingChatMessage(event);
        }
      },
    });

    wsRef.current = client;
    client.connect();

    return () => {
      client.close();
      if (wsRef.current === client) {
        wsRef.current = null;
      }
    };
  }, [id, loading, error, refreshScoreboard]);

  const handleSimulateStep = async () => {
    setSimulating(true);
    setStreamError("");
    try {
      const result = await simulateMatch(id, "step");
      if (result?.scoreboard) {
        setScoreboard(result.scoreboard);
      }
      if (result?.ball) {
        const seq = Number(result.ball.seq);
        if (seq > lastSeqRef.current) {
          lastSeqRef.current = seq;
          wsRef.current?.setLastSeq(seq);
        }
        setBalls((prev) => mergeBallsOrdered(prev, [result.ball]));
      }
    } catch (err) {
      setStreamError(getApiErrorMessage(err, "Failed to simulate next delivery."));
    } finally {
      setSimulating(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          to="/"
          className="inline-flex items-center gap-2 text-xs font-semibold text-slate-400 transition hover:text-emerald-400"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Back to Match Centre
        </Link>

        <div className="flex flex-wrap items-center gap-2.5">
          {isAdmin && (
            <button
              type="button"
              onClick={handleSimulateStep}
              disabled={simulating || loading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-60"
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              {simulating ? "Bowling…" : "Simulate Ball"}
            </button>
          )}
          <button
            type="button"
            onClick={refreshScoreboard}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900/60 px-3 py-2 text-xs font-medium text-slate-300 transition hover:border-slate-500 hover:text-white"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Sync Score
          </button>
        </div>
      </div>

      {streamError && (
        <div
          role="alert"
          className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200"
        >
          {streamError}
        </div>
      )}

      {loading && <LoadingSkeleton rows={3} height="h-36" />}

      {!loading && error && (
        <ErrorState
          title="Unable to load match"
          message={error}
          onRetry={loadInitialMatch}
        />
      )}

      {!loading && !error && scoreboard && (
        <>
          <Scoreboard scoreboard={scoreboard} connectionStatus={connectionStatus} />

          <div className="grid gap-6 lg:grid-cols-3">
            <div className="space-y-6 lg:col-span-2">
              <BallFeed balls={balls} />
              <FanChat matchId={id} incomingMessage={incomingChatMessage} />
            </div>
            <div className="space-y-6">
              <PredictionCard
                matchId={id}
                scoreboard={scoreboard}
                lockedOverKey={lockedOverKey}
                refreshKey={leaderboardRefreshKey}
              />
              <AskTheMatch matchId={id} />
              <Leaderboard matchId={id} refreshKey={leaderboardRefreshKey} />
            </div>
          </div>
        </>
      )}
    </div>
  );
}
