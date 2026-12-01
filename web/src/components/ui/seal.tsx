import { useId } from "react";
import { cn } from "@/lib/utils";

/**
 * A round stamp: text set round the rim and a tick in the middle. Shown only
 * where the claim it makes has been checked against the data (the hero uses it
 * when the settlement really does tie), so it is a result, not decoration.
 */
export function Seal({ text, size = 108, className }: { text: string; size?: number; className?: string }) {
  const id = `seal-${useId().replace(/:/g, "")}`;
  // The rim text is repeated so it fills the circle whatever its length.
  const rim = `${text} · `.repeat(2).toUpperCase();
  return (
    <svg width={size} height={size} viewBox="0 0 120 120" role="img" aria-label={text}
      className={cn("drop-shadow-md", className)}>
      <circle cx="60" cy="60" r="58" className="fill-accent-strong" />
      <circle cx="60" cy="60" r="53" fill="none" strokeWidth="1" className="stroke-white/50" />
      <circle cx="60" cy="60" r="30" fill="none" strokeWidth="1" className="stroke-white/50" />
      <defs><path id={id} d="M60 60 m-41 0 a41 41 0 1 1 82 0 a41 41 0 1 1 -82 0" /></defs>
      <text className="fill-white text-[9.5px] font-medium" letterSpacing="2.1">
        <textPath href={`#${id}`} textLength="250" lengthAdjust="spacing">{rim}</textPath>
      </text>
      <path d="M46 61 L56 71 L75 49" fill="none" stroke="white" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
