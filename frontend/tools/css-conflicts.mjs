/**
 * Where the stylesheet fights itself.
 *
 * Asked for directly: "I think we have a core design issue as well like with
 * the cascade or js fighting or something causing the flashing. Can we write
 * code to determine how why or what? … look for conflicts or redeclairs etc."
 *
 * This is the static half — the cascade read from the bytes, before anything
 * renders. It has already been worth it once: `.hd-musicstart__title` declares
 * `font-size` twice in one rule, the first a `min()` and the second a
 * `clamp()`, and the first is simply dead. Nothing reports that; the browser
 * quietly takes the last one.
 *
 * Four questions, in the order they cost:
 *
 *   1. DEAD  — a property declared twice inside ONE rule. The earlier one can
 *              never apply. Always a mistake, never a technique.
 *   2. FIGHT — the same property set for the same selector by several rules at
 *              equal specificity. Source order decides, so an edit anywhere
 *              between them silently changes the answer.
 *   3. FORCE — `!important`: a place where the cascade was lost rather than
 *              designed, and where the next conflict is unwinnable.
 *   4. SHOUT — the same property set at wildly different specificity. Usually
 *              the residue of a fight someone already lost.
 *
 * Deliberately not a style linter. Every finding is a place where two pieces of
 * code disagree about one value — which is the shape of a flicker: two answers,
 * and whichever runs last owns the frame.
 *
 *   node tools/css-conflicts.mjs [path/to/file.css] [--all]
 */
import { relative } from 'node:path';
import { fileURLToPath } from 'node:url';

import { RUNTIME_CSS_PATH, readRuntimeCss, runtimeCssLocator } from './runtime-css.mjs';

const DEFAULT_TARGET = RUNTIME_CSS_PATH;

/**
 * Read a stylesheet and answer the four questions.
 *
 * Exported so the suite can gate on it rather than only a human running it —
 * see `css-conflicts.test.js`. `css` is for planting a known defect and
 * checking the analyzer still finds it; a report nobody can falsify is not
 * evidence.
 *
 * @param {{ target?: string, css?: string }} [options]
 */
export function analyse({ target = DEFAULT_TARGET, css: source = null } = {}) {
  // The runtime's entry is an @import index; reading it inlined is what makes
  // the cascade below the whole cascade. A plain file comes back as itself.
  const css = source ?? readRuntimeCss(target);

  /* Comments blanked rather than removed, so every offset still maps to the
   * line it came from. A report with drifted line numbers is worse than none. */
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '));
  const lineOf = (index) => stripped.slice(0, index).split('\n').length;

  /* Rules, each carrying the at-rule context it sits in.
   *
   * Context is what stops this crying wolf: the same selector inside
   * `@media (prefers-color-scheme: dark)` is not fighting the one outside it,
   * it is answering a different question. */
  const rules = [];
  const stack = [];
  let cursor = 0;
  while (cursor < stripped.length) {
    const brace = stripped.indexOf('{', cursor);
    if (brace === -1) break;
    const close = stripped.indexOf('}', cursor);
    if (close !== -1 && close < brace) {
      stack.pop();
      cursor = close + 1;
      continue;
    }

    const prelude = stripped.slice(cursor, brace).trim().replace(/^[};]+/, '').trim();
    if (prelude.startsWith('@')) {
      if (/^@(media|supports|container|layer|scope)/.test(prelude)) {
        stack.push(prelude);
        cursor = brace + 1;
      } else {
        // @keyframes and friends: skip the whole block, percentages are not rules.
        let depth = 1;
        let scan = brace + 1;
        while (scan < stripped.length && depth > 0) {
          if (stripped[scan] === '{') depth += 1;
          else if (stripped[scan] === '}') depth -= 1;
          scan += 1;
        }
        cursor = scan;
      }
      continue;
    }

    let end = brace + 1;
    let depth = 1;
    while (end < stripped.length && depth > 0) {
      if (stripped[end] === '{') depth += 1;
      else if (stripped[end] === '}') depth -= 1;
      end += 1;
    }
    const body = stripped.slice(brace + 1, end - 1);
    if (!body.includes('{') && prelude) {
      rules.push({ prelude, body, at: [...stack], line: lineOf(brace) });
    }
    cursor = end;
  }

  /** A rule's declarations in order. Splits on `;` outside parens, so `min()`
   *  and `clamp()` survive intact. */
  function declarations(body) {
    const parts = [];
    let depth = 0;
    let buf = '';
    for (const ch of body) {
      if (ch === '(') depth += 1;
      if (ch === ')') depth -= 1;
      if (ch === ';' && depth === 0) {
        parts.push(buf);
        buf = '';
        continue;
      }
      buf += ch;
    }
    parts.push(buf);
    return parts
      .map((part) => part.trim())
      .filter(Boolean)
      .map((part) => {
        const colon = part.indexOf(':');
        if (colon === -1) return null;
        return {
          prop: part.slice(0, colon).trim().toLowerCase(),
          value: part.slice(colon + 1).trim(),
        };
      })
      .filter(Boolean);
  }

  /** Rough specificity: enough to tell "equal" from "far apart", not a spec
   *  implementation. Pseudo-elements and pseudo-classes are dropped first so
   *  `:hover` does not read as a type selector. */
  /** A selector list split on its top-level commas only.
   *
   * `:is(.a, .b) .c, .d` is two selectors, not four; splitting on every comma
   * turned the detail sheets' eight-state block — one `:is(...)` list per state
   * — into fragments like `.hd-pickchip` that then "fought" the real
   * `.hd-pickchip` rule at equal specificity. The analyzer was reporting its
   * own parse, not the cascade. */
  function splitSelectors(prelude) {
    const out = [];
    let depth = 0;
    let start = 0;
    for (let i = 0; i < prelude.length; i += 1) {
      const ch = prelude[i];
      if (ch === '(' || ch === '[') depth += 1;
      else if (ch === ')' || ch === ']') depth = Math.max(0, depth - 1);
      else if (ch === ',' && depth === 0) {
        out.push(prelude.slice(start, i));
        start = i + 1;
      }
    }
    out.push(prelude.slice(start));
    return out.map((s) => s.trim()).filter(Boolean);
  }

  function specificity(selector) {
    // `:is()`, `:not()` and `:has()` carry their arguments' specificity;
    // `:where()` carries none. Everything else pseudo contributes a class.
    const bare = selector
      .replace(/:where\([^)]*\)/gi, ' ')
      .replace(/:(is|not|has)\(([^)]*)\)/gi, ' $2 ')
      .replace(/::?[a-z-]+(\([^)]*\))?/gi, ' ');
    const ids = (bare.match(/#[\w-]+/g) ?? []).length;
    const classes = (bare.match(/\.[\w-]+/g) ?? []).length
      + (bare.match(/\[[^\]]+\]/g) ?? []).length;
    const types = (bare.match(/(^|[\s>+~])[a-z][\w-]*/gi) ?? []).length;
    return ids * 100 + classes * 10 + types;
  }

  const dead = [];
  const forced = [];
  /** `${atRules}|${selector}|${property}` -> every place it is set */
  const byTarget = new Map();

  for (const rule of rules) {
    const decls = declarations(rule.body);
    const seen = new Map();
    for (const decl of decls) {
      if (/!important/.test(decl.value)) {
        forced.push({ line: rule.line, sel: rule.prelude, prop: decl.prop });
      }
      if (seen.has(decl.prop)) {
        dead.push({
          line: rule.line,
          sel: rule.prelude,
          prop: decl.prop,
          overridden: seen.get(decl.prop),
          wins: decl.value,
        });
      }
      seen.set(decl.prop, decl.value);
    }
    // `.a, .b { }` is two targets, not one.
    for (const sel of splitSelectors(rule.prelude)) {
      for (const decl of decls) {
        const key = `${rule.at.join(' ')}|${sel}|${decl.prop}`;
        if (!byTarget.has(key)) byTarget.set(key, []);
        byTarget.get(key).push({ ...decl, line: rule.line, sel, at: rule.at });
      }
    }
  }

  const fights = [];
  const shouts = [];
  for (const [key, hits] of byTarget) {
    if (hits.length < 2) continue;
    const [, sel, prop] = key.split('|');
    const values = new Set(hits.map((h) => h.value.replace(/\s+/g, ' ')));
    if (values.size < 2) continue;              // the same answer twice is harmless
    /* A property set twice inside ONE rule is already DEAD, which is the more
     * precise diagnosis — the earlier declaration cannot apply at all, rather
     * than losing a race with a rule somewhere else. Reporting it in both
     * columns would double-count a single defect and inflate the fight list
     * with things that are not fights. */
    if (new Set(hits.map((h) => h.line)).size === 1) continue;
    const specs = hits.map((h) => specificity(h.sel));
    if (new Set(specs).size === 1) {
      fights.push({ sel, prop, at: hits[0].at, lines: hits.map((h) => h.line), values: [...values] });
    } else if (Math.max(...specs) - Math.min(...specs) >= 20) {
      shouts.push({ sel, prop, lines: hits.map((h) => h.line), specs });
    }
  }

  return { target, rules, dead, fights, forced, shouts };
}

// --- reporting, when run directly ------------------------------------------

const invokedDirectly = process.argv[1]
  && fileURLToPath(import.meta.url) === process.argv[1];

if (invokedDirectly) {
  const target = process.argv.slice(2).find((a) => a.endsWith('.css')) ?? DEFAULT_TARGET;
  const showAll = process.argv.includes('--all');
  const { rules, dead, fights, forced, shouts } = analyse({ target });
  const rel = relative(process.cwd(), target);
  // Lines are of the inlined sheet; named by the part file they live in,
  // because a line number on the entry would point at nothing but an @import.
  // One locator for the whole report: building one reads every part, and
  // --all prints hundreds of lines.
  const where = runtimeCssLocator(target);
  const place = (line) => {
    const at = where(line);
    return `${relative(process.cwd(), at.file)}:${at.line}`;
  };
  const cap = (list) => (showAll ? list : list.slice(0, 10));
  const rest = (list) => (showAll || list.length <= 10 ? '' : `  … ${list.length - 10} more (--all)\n`);

  console.log(`${rel}: ${rules.length} rules\n`);

  console.log(`DEAD — set twice in one rule, so the first can never apply  [${dead.length}]`);
  for (const d of cap(dead)) {
  console.log(`  ${place(d.line)}  ${d.sel}`);
  console.log(`      ${d.prop}: ${d.overridden}    <- dead`);
  console.log(`      ${d.prop}: ${d.wins}`);
}
  process.stdout.write(rest(dead));

  console.log(`\nFIGHT — same selector and property at equal specificity; source order decides  [${fights.length}]`);
  for (const f of cap(fights)) {
  const where = f.at.length ? `  in ${f.at.join(' ')}` : '';
  console.log(`  ${f.sel} { ${f.prop} }  at ${f.lines.map(place).join(', ')}${where}`);
  for (const v of f.values.slice(0, 3)) console.log(`      ${v}`);
}
  process.stdout.write(rest(fights));

  console.log(`\nFORCE — !important: the cascade lost rather than designed  [${forced.length}]`);
  for (const f of cap(forced)) console.log(`  ${place(f.line)}  ${f.sel} { ${f.prop} }`);
  process.stdout.write(rest(forced));

  console.log(`\nSHOUT — same property, specificity far apart  [${shouts.length}]`);
  for (const s of cap(shouts)) {
  console.log(`  ${s.sel} { ${s.prop} }  at ${s.lines.map(place).join(', ')}  spec ${s.specs.join(' vs ')}`);
}
  process.stdout.write(rest(shouts));

  const disagreements = dead.length + fights.length;
  console.log(`\n${disagreements} place${disagreements === 1 ? '' : 's'} where two declarations disagree about one value.`);
}
