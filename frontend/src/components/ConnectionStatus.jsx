import { Radio, RefreshCw, WifiOff } from "lucide-react";

const STATUS_META = {
  live: {
    label: "LIVE",
    icon: Radio,
    className: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    dot: "bg-emerald-400 animate-pulse",
  },
  reconnecting: {
    label: "RECONNECTING",
    icon: RefreshCw,
    className: "border-amber-500/40 bg-amber-500/15 text-amber-300",
    dot: "bg-amber-400",
  },
  disconnected: {
    label: "DISCONNECTED",
    icon: WifiOff,
    className: "border-rose-500/40 bg-rose-500/15 text-rose-300",
    dot: "bg-rose-400",
  },
};

export default function ConnectionStatus({ status = "disconnected" }) {
  const meta = STATUS_META[status] || STATUS_META.disconnected;
  const Icon = meta.icon;

  return (
    <span
      role="status"
      aria-live="polite"
      className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-[11px] font-bold tracking-wider ${meta.className}`}
    >
      <span className={`h-2 w-2 rounded-full ${meta.dot}`} aria-hidden="true" />
      <Icon
        className={`h-3.5 w-3.5 ${status === "reconnecting" ? "animate-spin" : ""}`}
        aria-hidden="true"
      />
      {meta.label}
    </span>
  );
}
