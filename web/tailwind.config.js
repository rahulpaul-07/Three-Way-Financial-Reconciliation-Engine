/** @type {import('tailwindcss').Config} */
// Colours are CSS variables (see src/index.css) so the forest ground and the
// sand surfaces share one set of utility names: a surface redefines the
// variables and everything inside it follows.
const v = (name) => `rgb(var(--${name}) / <alpha-value>)`;

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "media",
  theme: {
    extend: {
      colors: {
        paper: v("paper"),
        sheet: v("sheet"),
        card: v("card"),
        rule: v("rule"),
        ink: v("ink"),
        graphite: v("graphite"),
        tick: v("tick"),
        redink: v("redink"),
        pencil: v("pencil"),
        settled: v("settled"),
        accent: v("accent"),
        "accent-strong": v("accent-strong"),
        "accent-text": v("accent-text"),
        forest: v("forest"),
        "forest-deep": v("forest-deep"),
        sand: v("sand"),
      },
      fontFamily: {
        // Fraunces for headings and figures, DM Sans for text. `serif` keeps
        // its name because headings and figures already use it.
        serif: ['"Fraunces Variable"', "Georgia", "Cambria", "serif"],
        sans: ['"DM Sans Variable"', "system-ui", "-apple-system", "Segoe UI", "sans-serif"],
        mono: ['"Geist Mono"', "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
      fontSize: {
        // A modular scale (ratio 1.25) for the UI, plus a display step.
        xs: ["0.75rem", { lineHeight: "1.1rem" }],
        sm: ["0.875rem", { lineHeight: "1.35rem" }],
        base: ["1rem", { lineHeight: "1.6rem" }],
        lg: ["1.25rem", { lineHeight: "1.8rem" }],
        xl: ["1.5625rem", { lineHeight: "2.1rem" }],
        "2xl": ["1.953rem", { lineHeight: "2.4rem" }],
        "3xl": ["2.441rem", { lineHeight: "2.8rem" }],
        hero: ["clamp(2.5rem, 5.4vw, 4.75rem)", { lineHeight: "1.02", letterSpacing: "-0.03em" }],
      },
      maxWidth: { prose: "68ch", page: "76rem" },
      borderRadius: { sm: "6px", DEFAULT: "8px", md: "12px", lg: "18px", xl: "24px" },
      boxShadow: {
        // Soft and low, the way a card rests on paper. Two layers: a contact
        // shadow and a wider fall-off.
        card: "0 1px 2px rgb(0 0 0 / 0.16), 0 12px 32px -12px rgb(0 0 0 / 0.45)",
        lift: "0 2px 4px rgb(0 0 0 / 0.18), 0 22px 44px -16px rgb(0 0 0 / 0.55)",
      },
    },
  },
  plugins: [],
};
