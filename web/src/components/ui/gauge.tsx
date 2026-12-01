import { cn } from "@/lib/utils";

/**
 * A ring gauge for one ratio. The figure is passed in already formatted: the
 * dashboard computes nothing, so the ring and the number come from the same
 * value the engine reported. The arc uses `pathLength="100"` so its length is
 * a percentage whatever the radius.
 */
export function Gauge({ value, display, label, size = 104, className }: {
  value: number; display: string; label: string; size?: number; className?: string;
}) {
  const ratio = Math.min(1, Math.max(0, value));
  const r = 42;
  return (
    <figure className={cn("flex items-center gap-4", className)}>
      <svg width={size} height={size} viewBox="0 0 100 100" role="img" aria-label={`${label}: ${display}`} className="shrink-0 -rotate-90">
        <circle cx="50" cy="50" r={r} fill="none" strokeWidth="9" className="stroke-rule" />
        <circle cx="50" cy="50" r={r} fill="none" strokeWidth="9" strokeLinecap="round" pathLength={100}
          strokeDasharray="100" strokeDashoffset={100 * (1 - ratio)} className="arc-fill stroke-accent" />
        <text x="50" y="50" textAnchor="middle" dominantBaseline="central" transform="rotate(90 50 50)"
          className="num fill-ink font-serif text-[22px]">{display}</text>
      </svg>
      <figcaption className="max-w-[9rem] text-xs font-medium uppercase leading-snug tracking-wide text-graphite">{label}</figcaption>
    </figure>
  );
}
