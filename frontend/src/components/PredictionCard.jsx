import { useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle2, Lock, Sparkles, Target } from "lucide-react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import {
  fetchMyPredictions,
  getApiErrorMessage,
  submitPrediction,
} from "../services/api";

const BUCKETS = [
  { id: "0-5", label: "0–5 Runs", hint: "Tight over" },
  { id: "6-10", label: "6–10 Runs", hint: "Balanced" },
  { id: "11+", label: "11+ Runs", hint: "Big over" },
];

export default function PredictionCard({
  matchId,
  scoreboard,
  lockedOverKey = "",
  refreshKey = 0,
}) {
  const { isAuthenticated } = useAuth();
  const [myPredictions, setMyPredictions] = useState([]);
  const [selectedBucket, setSelectedBucket] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [loadingMine, setLoadingMine] = useState(false);

  const innings = scoreboard?.current_innings || 1;
  const legalBalls = scoreboard?.current_score?.legal_balls ?? 0;
  const isInningsComplete =
    scoreboard?.status === "completed" ||
    scoreboard?.current_score?.status === "completed";

  // Target the next open over (0-indexed in API):
  // If 0 legal balls bowled in the current over, over N is still open ONLY if no ball exists in it.
  // Once any ball is bowled in over N, the next open over is N + 1.
  const currentOverIndex = Math.floor(legalBalls / 6);
  const currentOverHasBall = legalBalls % 6 > 0 || lockedOverKey === `${innings}-${currentOverIndex}`;
  const targetOverIndex = currentOverHasBall ? currentOverIndex + 1 : currentOverIndex;

  const isTargetLocked =
    isInningsComplete ||
    lockedOverKey === `${innings}-${targetOverIndex}`;

  const loadMyPredictions = useCallback(async () => {
    if (!isAuthenticated || !matchId) {
      setMyPredictions([]);
      return;
    }
    setLoadingMine(true);
    try {
      const data = await fetchMyPredictions(matchId);
      setMyPredictions(Array.isArray(data?.predictions) ? data.predictions : []);
    } catch {
      // Keep UI clean; submission errors are shown inline.
    } finally {
      setLoadingMine(false);
    }
  }, [isAuthenticated, matchId]);

  useEffect(() => {
    loadMyPredictions();
  }, [loadMyPredictions, refreshKey]);

  const existingForTarget = useMemo(
    () =>
      myPredictions.find(
        (p) => p.innings === innings && p.over_number === targetOverIndex
      ) || null,
    [myPredictions, innings, targetOverIndex]
  );

  const recentScored = useMemo(
    () => [...myPredictions].reverse().slice(0, 3),
    [myPredictions]
  );

  const handleSubmit = async () => {
    if (!selectedBucket || submitting || existingForTarget || isTargetLocked) return;
    setError("");
    setSuccess("");
    setSubmitting(true);
    try {
      const created = await submitPrediction(matchId, {
        innings,
        over: targetOverIndex,
        bucket: selectedBucket,
      });
      setMyPredictions((prev) => [
        ...prev.filter(
          (p) => !(p.innings === created.innings && p.over_number === created.over_number)
        ),
        created,
      ]);
      setSuccess(
        `Locked in "${created.bucket}" for Innings ${created.innings}, Over ${created.over_number + 1}.`
      );
      setSelectedBucket("");
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not submit prediction."));
      // Refresh in case over just locked or duplicate already existed on server.
      loadMyPredictions();
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section
      aria-label="Next over prediction"
      className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1222]"
    >
      <div className="flex items-center justify-between border-b border-slate-800/80 px-5 py-3.5">
        <div className="flex items-center gap-2">
          <Target className="h-4 w-4 text-emerald-400" aria-hidden="true" />
          <h2 className="text-xs font-bold uppercase tracking-wider text-emerald-400">
            Over Prediction
          </h2>
        </div>
        <span className="rounded-md bg-slate-800/90 px-2 py-0.5 font-mono text-[11px] text-slate-300">
          Inn {innings} · Ov {targetOverIndex + 1}
        </span>
      </div>

      <div className="p-5 space-y-4">
        <div className="flex items-center justify-between gap-2 text-xs">
          <p className="text-slate-300">
            Predict total runs in <span className="font-semibold text-white">Over {targetOverIndex + 1}</span>
          </p>
          {isTargetLocked && (
            <span className="inline-flex items-center gap-1 rounded-full border border-amber-500/40 bg-amber-500/15 px-2.5 py-0.5 text-[10px] font-bold uppercase text-amber-300">
              <Lock className="h-3 w-3" aria-hidden="true" />
              Prediction Locked
            </span>
          )}
        </div>

        <p className="text-[11px] text-slate-500">
          Scoring: <span className="text-emerald-400 font-semibold">10 pts</span> exact ·{" "}
          <span className="text-sky-300 font-semibold">3 pts</span> adjacent ·{" "}
          <span>0 pts</span> other.
        </p>

        {!isAuthenticated ? (
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-center">
            <p className="text-xs text-slate-300">
              Sign in to submit your prediction and compete on the live leaderboard.
            </p>
            <Link
              to="/login"
              className="mt-3 inline-flex items-center justify-center rounded-lg bg-emerald-500 px-4 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400"
            >
              Sign in to Predict
            </Link>
          </div>
        ) : existingForTarget ? (
          <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-4">
            <div className="flex items-center gap-2 text-xs font-semibold text-emerald-300">
              <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>Prediction submitted for Over {targetOverIndex + 1}</span>
            </div>
            <div className="mt-2 flex items-center justify-between text-xs">
              <span className="text-slate-300">
                Your pick:{" "}
                <strong className="font-mono text-white">{existingForTarget.bucket} runs</strong>
              </span>
              <span className="rounded bg-slate-900/80 px-2 py-0.5 font-mono text-[10px] uppercase text-emerald-300">
                {existingForTarget.is_scored ? `${existingForTarget.points} pts` : "Pending"}
              </span>
            </div>
          </div>
        ) : (
          <>
            <div className="grid grid-cols-3 gap-2">
              {BUCKETS.map((b) => {
                const isSelected = selectedBucket === b.id;
                const disabled = isTargetLocked || submitting || loadingMine;
                return (
                  <button
                    key={b.id}
                    type="button"
                    disabled={disabled}
                    aria-pressed={isSelected}
                    onClick={() => {
                      setError("");
                      setSelectedBucket(b.id);
                    }}
                    className={[
                      "flex flex-col items-center justify-center rounded-xl border px-2 py-3 text-center transition focus:outline-none focus:ring-2 focus:ring-emerald-400/50",
                      isSelected
                        ? "border-emerald-400 bg-emerald-500/20 text-white"
                        : "border-slate-700/80 bg-slate-900/60 text-slate-300 hover:border-slate-500 hover:text-white",
                      disabled ? "cursor-not-allowed opacity-50" : "",
                    ].join(" ")}
                  >
                    <span className="font-mono text-sm font-bold">{b.id}</span>
                    <span className="mt-0.5 text-[10px] text-slate-400">{b.hint}</span>
                  </button>
                );
              })}
            </div>

            <button
              type="button"
              onClick={handleSubmit}
              disabled={!selectedBucket || submitting || isTargetLocked}
              className="w-full rounded-xl bg-emerald-500 px-4 py-2.5 text-xs font-bold text-slate-950 transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting
                ? "Submitting…"
                : isTargetLocked
                ? "Prediction Locked"
                : selectedBucket
                ? `Submit "${selectedBucket}" for Over ${targetOverIndex + 1}`
                : "Select a run bucket"}
            </button>
          </>
        )}

        {error && (
          <div
            role="alert"
            className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200"
          >
            {error}
          </div>
        )}

        {success && (
          <div
            role="status"
            className="rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200"
          >
            {success}
          </div>
        )}

        {isAuthenticated && recentScored.length > 0 && (
          <div className="border-t border-slate-800/80 pt-3">
            <p className="mb-2 flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">
              <Sparkles className="h-3 w-3 text-emerald-400" aria-hidden="true" />
              Your Recent Picks
            </p>
            <ul className="space-y-1.5">
              {recentScored.map((p) => (
                <li
                  key={p.id}
                  className="flex items-center justify-between rounded-lg bg-slate-900/60 px-2.5 py-1.5 text-[11px]"
                >
                  <span className="text-slate-300">
                    I{p.innings} Ov {p.over_number + 1}:{" "}
                    <strong className="font-mono text-white">{p.bucket}</strong>
                    {p.actual_runs !== null && p.actual_runs !== undefined && (
                      <span className="ml-1 text-slate-500">(actual {p.actual_runs})</span>
                    )}
                  </span>
                  <span
                    className={`font-mono font-bold ${
                      !p.is_scored
                        ? "text-slate-400"
                        : p.points === 10
                        ? "text-emerald-400"
                        : p.points === 3
                        ? "text-sky-300"
                        : "text-slate-500"
                    }`}
                  >
                    {p.is_scored ? `+${p.points}` : "…"}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}
