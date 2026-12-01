import { cn } from "@/lib/utils";

export interface DonutSegment { key: string; label: string; n: number; color: string }

/**
 * Parts of one whole as a ring, with the whole in the middle. Arcs use
 * `pathLength="100"`, so each segment's length is its share in percent. The
 * legend beside it repeats every figure, so colour is never the only carrier.
 */
export function Donut({ segments, total, caption, size = 132, className }: {
  segments: DonutSegment[]; total: number; caption: string; size?: number; className?: string;
}) {
  const r = 42;
  const shown = segments.filter((s) => s.n > 0);
  let from = 0;
  const arcs = shown.map((s) => {
    const share = total > 0 ? (s.n / total) * 100 : 0;
    const arc = { ...s, share, from };
    from += share;
    return arc;
  });
  const summary = shown.map((s) => `${s.label} ${s.n}`).join(", ");
  return (
    <div className={cn("flex flex-wrap items-center gap-x-6 gap-y-4", className)}>
      <svg width={size} height={size} viewBox="0 0 100 100" role="img" aria-label={`${caption}: ${summary}`} className="shrink-0 -rotate-90">
        <circle cx="50" cy="50" r={r} fill="none" strokeWidth="11" className="stroke-rule/50" />
        {arcs.map((a) => (
          <circle key={a.key} cx="50" cy="50" r={r} fill="none" strokeWidth="11" pathLength={100}
            strokeDasharray={`${Math.max(a.share - 0.8, 0.2)} 100`} strokeDashoffset={-a.from}
            style={{ stroke: a.color }} />
        ))}
        <g transform="rotate(90 50 50)" textAnchor="middle">
          <text x="50" y="48" dominantBaseline="central" className="num fill-ink font-serif text-[20px]">{total}</text>
          <text x="50" y="63" dominantBaseline="central" className="fill-graphite text-[7px] uppercase" letterSpacing="0.8">{caption}</text>
        </g>
      </svg>
      <ul className="grid gap-1.5 text-sm">
        {shown.map((s) => (
          <li key={s.key} className="flex items-center gap-2">
            <span aria-hidden className="h-2.5 w-2.5 rounded-full" style={{ background: s.color }} />
            <span className="text-graphite">{s.label}</span>
            <span className="num ml-auto pl-4 font-medium">{s.n}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
