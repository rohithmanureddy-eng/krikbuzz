import { AlertTriangle, RefreshCw } from "lucide-react";

export default function ErrorState({ title = "Unable to load data", message, onRetry }) {
  return (
    <div
      role="alert"
      className="flex flex-col items-start justify-between gap-4 rounded-2xl border border-rose-500/30 bg-rose-500/10 p-6 sm:flex-row sm:items-center"
    >
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" aria-hidden="true" />
        <div>
          <h3 className="text-sm font-semibold text-white">{title}</h3>
          {message && <p className="mt-1 text-xs text-rose-200/90">{message}</p>}
        </div>
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex shrink-0 items-center gap-2 rounded-xl border border-rose-400/40 bg-rose-500/20 px-4 py-2 text-xs font-semibold text-white transition hover:bg-rose-500/30"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          Retry
        </button>
      )}
    </div>
  );
}
