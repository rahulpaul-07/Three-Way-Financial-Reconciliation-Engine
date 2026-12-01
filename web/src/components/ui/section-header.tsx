import { cn } from "@/lib/utils";
import { BlurFade } from "./blur-fade";

/**
 * The opening of a section: a folio and an eyebrow over a hairline, the title
 * in the display serif, and a short lede. The folio is the one place a
 * section's number appears, in the accent colour.
 */
export function SectionHeader({ folio, eyebrow, title, children, className }: {
  folio: string; eyebrow: string; title: React.ReactNode; children?: React.ReactNode; className?: string;
}) {
  return (
    <BlurFade className={cn("grid gap-x-12 gap-y-6 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] lg:items-end", className)}>
      <div>
        <p className="flex items-center gap-3 text-xs font-medium uppercase tracking-[0.18em]">
          <span className="num text-accent-text">{folio}</span>
          <span aria-hidden className="h-px w-10 bg-rule" />
          <span className="text-graphite">{eyebrow}</span>
        </p>
        <h2 className="mt-5 text-balance text-[clamp(2rem,4.4vw,3.5rem)] leading-[1.05] tracking-tight">{title}</h2>
      </div>
      {children && <div className="max-w-prose text-base leading-relaxed text-graphite sm:text-lg lg:pb-1">{children}</div>}
    </BlurFade>
  );
}
