import type { Meta } from "@/lib/types";
import { REPO, REPORT, VIDEO, blob } from "./links";

const LINK = "font-medium text-ink underline decoration-rule underline-offset-4 transition-colors hover:decoration-accent";

export function Footer({ meta }: { meta: Meta | null }) {
  return (
    <footer className="border-t border-rule bg-forest-deep">
      <div className="mx-auto grid max-w-page gap-10 px-5 py-14 text-sm text-graphite sm:grid-cols-[1.4fr_1fr_1fr] sm:px-8">
        <div className="max-w-sm">
          <p className="font-serif text-xl font-medium text-ink">Three-way payment reconciliation engine</p>
          <p className="mt-3 leading-relaxed">Built by Rahul Paul. Python engine, MIT licensed. Every figure on this page is produced by the engine and its evaluator at build time.</p>
          {meta && (
            <p className="mt-3 text-xs">
              Data built {new Date(meta.generated_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })} from commit{" "}
              <a className="underline decoration-rule underline-offset-2 hover:text-ink" href={`${REPO}/commit/${meta.commit}`}>{meta.commit}</a>.
            </p>
          )}
        </div>
        <ul className="space-y-2.5">
          <li><a className={LINK} href={REPO}>Source code</a></li>
          <li><a className={LINK} href={REPORT}>Static HTML report</a></li>
          <li><a className={LINK} href={VIDEO}>Five-minute walkthrough</a></li>
        </ul>
        <ul className="space-y-2.5">
          <li><a className={LINK} href={blob("ARCHITECTURE.md")}>Architecture</a></li>
          <li><a className={LINK} href={blob("DECISIONS.md")}>Design decisions</a></li>
          <li><a className={LINK} href={blob("NOTES.md")}>Build notes</a></li>
        </ul>
      </div>
    </footer>
  );
}
