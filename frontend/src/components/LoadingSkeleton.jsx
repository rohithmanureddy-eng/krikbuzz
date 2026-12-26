export default function LoadingSkeleton({ rows = 3, height = "h-24" }) {
  return (
    <div className="space-y-4" aria-busy="true" aria-label="Loading content">
      {Array.from({ length: rows }).map((_, idx) => (
        <div
          key={idx}
          className={`${height} animate-pulse rounded-2xl border border-slate-800/70 bg-slate-900/60`}
        />
      ))}
    </div>
  );
}
