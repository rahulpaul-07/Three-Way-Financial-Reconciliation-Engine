import { cn } from "@/lib/utils";

/**
 * A page section on one of two grounds. `forest` is the page itself and is
 * set off from its neighbours by a hairline; `sand` is a full-width light
 * band, which re-points the text and status tokens (see index.css) so what
 * is inside reads correctly on it.
 */
export function Section({ id, tone = "forest", children, className }: {
  id?: string; tone?: "forest" | "sand"; children: React.ReactNode; className?: string;
}) {
  return (
    <section id={id} className={cn("relative", tone === "sand" ? "tone-sand on-sand" : "border-t border-rule", className)}>
      {children}
    </section>
  );
}
