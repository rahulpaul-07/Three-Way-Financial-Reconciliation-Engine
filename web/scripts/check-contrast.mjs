// Checks the colour pairs the design actually uses against WCAG 2.x, reading
// the tokens straight from src/index.css so the check cannot drift from the
// stylesheet. Text needs 4.5:1; focus rings and graphics need 3:1.
//   npm run check:contrast
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../src/index.css", import.meta.url), "utf8");

/** Token map of the first rule whose selector matches `selector` exactly. */
function tokens(selector) {
  const start = css.indexOf(`${selector} {`);
  if (start < 0) throw new Error(`index.css has no rule for ${selector}`);
  const body = css.slice(css.indexOf("{", start) + 1, css.indexOf("}", start));
  const out = {};
  for (const m of body.matchAll(/--([a-z-]+):\s*(\d+)\s+(\d+)\s+(\d+)\s*;/g)) out[m[1]] = [+m[2], +m[3], +m[4]];
  return out;
}

const forest = tokens(":root");
const sand = { ...forest, ...tokens(".on-sand, .surface") };
const band = { ...sand, ...tokens(".tone-sand"), paper: sand.paper };

const lin = (c) => { const s = c / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
const ratio = (a, b) => { const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };
const WHITE = [255, 255, 255];

const checks = [];
const check = (name, fg, bg, min) => checks.push({ name, ratio: ratio(fg, bg), min });

const TEXT = ["ink", "graphite", "tick", "settled", "pencil", "redink", "accent-text"];
// Forest ground: page, lifted tray, and the deeper hero and footer.
for (const bg of ["paper", "sheet", "forest-deep"])
  for (const t of TEXT) check(`forest: ${t} on ${bg}`, forest[t], forest[bg], 4.5);
// Sand cards, cream cards on a sand band, and the nested wells inside them.
for (const [label, scope, card] of [["card", sand, sand.card], ["band card", band, band.card]]) {
  for (const t of TEXT) {
    check(`sand ${label}: ${t} on ${label}`, scope[t], card, 4.5);
    check(`sand ${label}: ${t} on sheet`, scope[t], scope.sheet, 4.5);
  }
}
// Headings and the eyebrow sit straight on the sand band.
for (const t of ["ink", "graphite", "accent-text"]) check(`band: ${t} on sand`, band[t], band.sand, 4.5);

check("white on accent-strong (buttons, active tab, seal)", WHITE, forest["accent-strong"], 4.5);
check("sand on forest (engine box)", forest.sand, forest.forest, 4.5);
check("focus ring on forest", forest.focus, forest.paper, 3);
check("focus ring on sand card", sand.focus, sand.card, 3);
check("focus ring on sand band", band.focus, band.sand, 3);
check("accent graphics on forest (gauge arc, progress)", forest.accent, forest.paper, 3);
check("accent graphics on forest-deep", forest.accent, forest["forest-deep"], 3);
check("accent graphics on sand card", sand.accent, sand.card, 3);
check("accent graphics on sand band card", band.accent, band.card, 3);

const failed = checks.filter((c) => c.ratio < c.min);
for (const c of failed) console.error(`FAIL ${c.ratio.toFixed(2)} < ${c.min}  ${c.name}`);
console.log(`${checks.length - failed.length} of ${checks.length} colour pairs pass`);
if (failed.length) process.exit(1);
