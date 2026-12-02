/**
 * The right-to-left lint (docs/TRANSLATING.md, "Right to left"): our
 * stylesheets say "start" and "end", not "left" and "right", so a page laid
 * out right to left (core/i18n.js puts dir="rtl" on the root) mirrors by
 * itself.
 *
 * Flagged in the screens' stylesheet (runtime/runtime.css and every file it
 * imports) and the admin's (admin/**.css):
 *   - margin-left/right, padding-left/right, border-left/right(-*), the four
 *     corner radii by side, scroll-margin/padding-left/right, and left:/right:
 *     as properties: use margin-inline-start/end, padding-inline-*,
 *     border-inline-*, border-start-start-radius..., inset-inline-start/end;
 *   - text-align: left|right (start|end), float/clear: left|right
 *     (inline-start|inline-end);
 *   - a four-value margin, padding or inset whose right and left differ
 *     (margin-block + margin-inline), and a border-radius that is not its own
 *     mirror image (the logical corner radii).
 *
 * A line that is physical on purpose says so in a comment on that line:
 * `/* rtl-physical: <why> *\/` (a device's safe-area edge, something centered
 * with translateX(-50%), a track's timeline, which runs left to right in every
 * language). frontend/tools/physical-css.test.js runs it; `node
 * tools/physical-css.js` (in frontend/) lists what it finds.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { runtimeCssFiles } from './runtime-css.mjs';

const HERE = import.meta.dirname ?? dirname(fileURLToPath(import.meta.url));
const FRONTEND = join(HERE, '..');
export const MARK = 'rtl-physical:';

const PHYSICAL_PROPERTY = new RegExp(
  '(?<![-\\w])(' + [
    'margin-(?:left|right)', 'padding-(?:left|right)', 'border-(?:left|right)(?:-[a-z]+)?',
    'border-(?:top|bottom)-(?:left|right)-radius', 'scroll-(?:margin|padding)-(?:left|right)', 'left', 'right',
  ].join('|') + ')\\s*:', 'g',
);
const PHYSICAL_VALUE = /(?<![-\w])(text-align|float|clear)\s*:\s*(left|right)\b/g;
const SHORTHAND = /(?<![-\w])(margin|padding|inset|border-radius)\s*:\s*([^;{}]+?)\s*(?:!important\s*)?(?=;|}|$)/g;

/** Values split on top-level spaces: `calc(1px + 2px) 0` is two. */
export function values(text) {
  const out = [];
  let depth = 0;
  let cur = '';
  for (const ch of text.trim()) {
    if (ch === '(') depth += 1;
    if (ch === ')') depth -= 1;
    if (/\s/.test(ch) && depth === 0) {
      if (cur) out.push(cur);
      cur = '';
    } else cur += ch;
  }
  if (cur) out.push(cur);
  return out;
}

/** True when a shorthand's sides are not their own mirror image. */
export function asymmetric(property, text) {
  const v = values(text);
  if (property === 'border-radius') {
    if (text.includes('/')) return false;
    // top-left, top-right, bottom-right, bottom-left
    const [a, b, c, d] = v.length === 2 ? [v[0], v[1], v[0], v[1]] : v.length === 3 ? [v[0], v[1], v[2], v[1]] : v;
    return v.length >= 2 && v.length <= 4 && !(a === b && c === d);
  }
  return v.length === 4 && v[1] !== v[3];
}

/** Every physical declaration in `css`, as [line, text]; lines carrying the mark are left out. */
export function physicalIn(css) {
  const found = [];
  let inComment = false;
  css.split('\n').forEach((raw, index) => {
    // The code on this line, comments removed (a comment may span lines).
    let code = '';
    let i = 0;
    while (i < raw.length) {
      if (inComment) {
        const end = raw.indexOf('*/', i);
        if (end < 0) { i = raw.length; break; }
        i = end + 2;
        inComment = false;
      } else {
        const start = raw.indexOf('/*', i);
        if (start < 0) { code += raw.slice(i); break; }
        code += raw.slice(i, start);
        i = start + 2;
        inComment = true;
      }
    }
    if (!code.trim() || raw.includes(MARK)) return;
    const hits = [];
    for (const m of code.matchAll(PHYSICAL_PROPERTY)) hits.push(m[0].trim());
    for (const m of code.matchAll(PHYSICAL_VALUE)) hits.push(m[0].trim());
    for (const m of code.matchAll(SHORTHAND)) if (asymmetric(m[1], m[2])) hits.push(m[0].trim());
    // `left:` inside a selector (`:is(.a, .b)` never says it; `[data-side='left']` has no colon after).
    if (hits.length) found.push([index + 1, hits.join('; ')]);
  });
  return found;
}

function walk(dir, out = []) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) walk(path, out);
    else if (entry.name.endsWith('.css')) out.push(path);
  }
  return out;
}

/** The stylesheets the lint reads: the runtime's (its imports) and the admin's. */
export function sheets() {
  const files = new Set([...runtimeCssFiles(), ...walk(join(FRONTEND, 'admin'))]);
  return [...files].sort();
}

/** `{ file: [[line, text]...] }` for every sheet with a physical declaration. */
export function scan() {
  const out = {};
  for (const file of sheets()) {
    const found = physicalIn(readFileSync(file, 'utf8'));
    if (found.length) out[relative(FRONTEND, file)] = found;
  }
  return out;
}

if (process.argv[1] && import.meta.filename === process.argv[1]) {
  const found = scan();
  for (const [file, lines] of Object.entries(found)) for (const [line, text] of lines) console.log(`${file}:${line}: ${text}`);
  console.log(`${Object.values(found).flat().length} physical declarations`);
}
