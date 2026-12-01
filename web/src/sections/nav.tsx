import { motion, useScroll, useSpring } from "framer-motion";
import { Github } from "lucide-react";
import { useEffect, useState } from "react";
import type { Engine, EngineState } from "@/hooks/use-engine";
import { cn } from "@/lib/utils";
import { REPO } from "./links";

const STATUS: Record<EngineState, { text: string; dot: string; title: string }> = {
  checking: { text: "Checking engine", dot: "bg-graphite animate-pulse", title: "Looking for the live engine" },
  live: { text: "Engine live", dot: "bg-tick", title: "Runs, uploads and generated batches use the live engine" },
  waking: { text: "Engine starting", dot: "bg-pencil animate-pulse", title: "The free-tier instance sleeps when idle and takes 30 to 60 seconds to start. Recorded runs work meanwhile." },
  offline: { text: "Recorded data", dot: "bg-graphite", title: "The live engine is unreachable, so the page shows recorded runs" },
};

const LINKS = [
  { id: "how", label: "How it works" },
  { id: "workbench", label: "Workbench" },
  { id: "evidence", label: "Evidence" },
  { id: "agent", label: "Agent" },
  { id: "principles", label: "Principles" },
];

/**
 * The section being read: the last one whose top has passed under the
 * header. Looked up by id on each check rather than held, because sections
 * mount late (the evidence chunk loads lazily and replaces its placeholder).
 */
function useActiveSection(ids: string[]) {
  const [active, setActive] = useState<string | null>(null);
  useEffect(() => {
    let frame = 0;
    const check = () => {
      frame = 0;
      const line = 120; // a little below the floating header
      let current: string | null = null;
      for (const id of ids) {
        const el = document.getElementById(id);
        if (el && el.getBoundingClientRect().top <= line) current = id;
      }
      setActive(current);
    };
    const onScroll = () => { if (!frame) frame = requestAnimationFrame(check); };
    check();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      cancelAnimationFrame(frame);
    };
  }, [ids]);
  return active;
}

const IDS = LINKS.map((l) => l.id);

/** A floating pill: brand, section links, engine status, source. */
export function NavBar({ engine }: { engine: Engine }) {
  // How far down the page you are, drawn along the pill's lower edge.
  const { scrollYProgress } = useScroll();
  const progress = useSpring(scrollYProgress, { stiffness: 120, damping: 30, mass: 0.3 });
  const active = useActiveSection(IDS);
  const s = STATUS[engine.state];
  const seconds = Math.round(engine.waitedMs / 1000);
  return (
    // The negative margin lets the hero's gradient run up behind the floating pill.
    <header className="sticky top-0 z-50 -mb-[4.5rem] px-3 pt-3 sm:px-6" style={{ paddingTop: "max(0.75rem, env(safe-area-inset-top, 0px))" }}>
      <div className="relative mx-auto max-w-page overflow-hidden rounded-full border border-rule bg-forest/85 shadow-lift backdrop-blur-md">
        <nav className="flex h-14 items-center gap-3 pl-4 pr-2 sm:gap-5 sm:pl-5" aria-label="Main">
          <a href="#top" className="flex shrink-0 items-center gap-2.5 font-serif text-[1.05rem] font-medium tracking-tight">
            <svg width="28" height="28" viewBox="0 0 32 32" aria-hidden>
              <circle cx="16" cy="16" r="16" className="fill-sand" />
              <path d="M8.5 17l5 5 10-11.5" className="stroke-forest" strokeWidth="3" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <span className="hidden sm:inline">Three-way reconciliation</span>
            <span className="sm:hidden">Recon</span>
          </a>
          <div className="ml-auto hidden items-center gap-0.5 text-sm lg:flex">
            {LINKS.map((l) => (
              <a key={l.id} href={`#${l.id}`} aria-current={active === l.id ? "location" : undefined}
                className={cn("relative rounded-full px-3.5 py-2 font-medium transition-colors",
                  active === l.id ? "text-white" : "text-graphite hover:text-ink")}>
                {active === l.id && (
                  <motion.span layoutId="nav-active" aria-hidden className="absolute inset-0 rounded-full bg-accent-strong"
                    transition={{ type: "spring", stiffness: 500, damping: 40 }} />
                )}
                <span className="relative">{l.label}</span>
              </a>
            ))}
          </div>
          <span title={s.title} aria-live="polite"
            className="ml-auto flex items-center gap-2 whitespace-nowrap rounded-full border border-rule px-3 py-1.5 text-xs font-medium text-graphite lg:ml-2">
            <span className={cn("h-2 w-2 shrink-0 rounded-full", s.dot)} aria-hidden />
            <span className="sr-only sm:not-sr-only">{s.text}</span>
            {engine.state === "waking" && seconds > 2 && <span className="num">{seconds}s</span>}
            {engine.state === "offline" && (
              <button onClick={engine.retry} className="underline underline-offset-2 hover:text-ink">
                Try again
              </button>
            )}
          </span>
          <a href={REPO} aria-label="Source on GitHub"
            className="rounded-full p-2.5 text-graphite transition-colors hover:bg-ink/10 hover:text-ink">
            <Github size={18} />
          </a>
        </nav>
        <motion.div aria-hidden style={{ scaleX: progress }} className="absolute inset-x-0 bottom-0 h-0.5 origin-left bg-accent" />
      </div>
    </header>
  );
}
