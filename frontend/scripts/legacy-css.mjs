/**
 * The stylesheet for a browser without color-mix() (Safari before 16.2,
 * Chrome before 111): the old iPads stuck on iOS 15, older Android tablets.
 *
 * The screens' styles use color-mix() some 550 times, nearly all of them over
 * custom properties (`color-mix(in srgb, var(--hd-accent) 20%, transparent)`).
 * A browser without it does not drop such a declaration when it reads the
 * sheet (a var() makes it valid until it is computed), so it never falls back
 * to the declaration before it: the property goes to its initial value. On a
 * wall that is a sheet's slider with no track, a chip with no ground and the
 * chosen mode's white label on a white sheet.
 *
 * So the old browser gets this copy of the whole stylesheet instead (swapped
 * in by the server's wall-boot.js before the first paint), the same rules in
 * the same order with every color-mix() replaced by a color it can draw:
 *
 *   - both colors literal (#hex, rgb(), a named color, transparent): the
 *     exact mix, in sRGB (an oklab mix is close enough for this);
 *   - a custom property at under half over transparent (a chip's ground, a
 *     slider's track): a neutral gray at twice the strength;
 *   - otherwise the stronger of the two: `var(--x) 60%, transparent` is
 *     var(--x), and `var(--a) 70%, var(--b)` is var(--a).
 *
 * A copy rather than a sheet of overrides, so the cascade is untouched: an
 * override would also beat the later, plainer rules that win today.
 * Approximate by design: a tint is lost, a control is never invisible. The
 * modern stylesheet and its size are not touched; a modern browser never
 * fetches this file.
 */

const NAMED = {
  transparent: [0, 0, 0, 0],
  white: [255, 255, 255, 1],
  black: [0, 0, 0, 1],
  red: [255, 0, 0, 1],
  blue: [0, 0, 255, 1],
};

/** Index of the parenthesis that closes the one at `open`, or -1. */
function closing(text, open) {
  let depth = 0;
  for (let i = open; i < text.length; i += 1) {
    if (text[i] === '(') depth += 1;
    else if (text[i] === ')') {
      depth -= 1;
      if (depth === 0) return i;
    }
  }
  return -1;
}

/** Split on the commas that are not inside parentheses. */
function topLevel(text) {
  const parts = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === '(') depth += 1;
    else if (ch === ')') depth -= 1;
    else if (ch === ',' && depth === 0) {
      parts.push(text.slice(start, i).trim());
      start = i + 1;
    }
  }
  parts.push(text.slice(start).trim());
  return parts;
}

/** "var(--x) 40%" or "40% var(--x)" → {color, pct|null}. */
function stop(text) {
  const match = /^(?:(-?[\d.]+)%\s+)?(.*?)(?:\s+(-?[\d.]+)%)?$/s.exec(text.trim());
  const pct = match[1] ?? match[3];
  return { color: match[2].trim(), pct: pct === undefined ? null : Number(pct) };
}

/** A literal color as [r, g, b, a], or null when it is not one we can read. */
export function literal(color) {
  const c = color.trim().toLowerCase();
  if (Object.hasOwn(NAMED, c)) return NAMED[c];
  let m = /^#([0-9a-f]{3,8})$/.exec(c);
  if (m) {
    let hex = m[1];
    if (hex.length === 3 || hex.length === 4) hex = [...hex].map((h) => h + h).join('');
    if (hex.length !== 6 && hex.length !== 8) return null;
    const n = (i) => parseInt(hex.slice(i, i + 2), 16);
    return [n(0), n(2), n(4), hex.length === 8 ? n(6) / 255 : 1];
  }
  m = /^rgba?\(([^()]*)\)$/.exec(c);
  if (m) {
    const parts = m[1].split(/[\s,/]+/).filter(Boolean);
    if (parts.length < 3 || parts.length > 4) return null;
    const channel = (p) => (p.endsWith('%') ? (Number(p.slice(0, -1)) * 255) / 100 : Number(p));
    const alpha = parts[3] === undefined ? 1 : parts[3].endsWith('%') ? Number(parts[3].slice(0, -1)) / 100 : Number(parts[3]);
    const out = [channel(parts[0]), channel(parts[1]), channel(parts[2]), alpha];
    return out.every(Number.isFinite) ? out : null;
  }
  return null;
}

const round = (n, places = 0) => Number(n.toFixed(places));

/** The color-mix() with these arguments, as something an old browser draws. */
function resolve(args) {
  const parts = topLevel(args);
  if (parts.length !== 3 || !/^in\s/.test(parts[0])) return null;
  const a = stop(parts[1]);
  const b = stop(parts[2]);
  let pa = a.pct;
  let pb = b.pct;
  if (pa === null && pb === null) [pa, pb] = [50, 50];
  else if (pa === null) pa = 100 - pb;
  else if (pb === null) pb = 100 - pa;
  const sum = pa + pb;
  if (!(sum > 0)) return null;
  // A sum under 100% leaves the rest transparent (CSS Color 5).
  const scale = Math.min(1, sum / 100);
  const wa = pa / sum;
  const wb = pb / sum;
  const ca = literal(a.color);
  const cb = literal(b.color);
  if (ca && cb) {
    // Premultiplied, as the spec mixes: a transparent side adds no hue.
    const alpha = ca[3] * wa + cb[3] * wb;
    if (alpha === 0) return 'transparent';
    const ch = (i) => round((ca[i] * ca[3] * wa + cb[i] * cb[3] * wb) / alpha);
    return `rgba(${ch(0)},${ch(1)},${ch(2)},${round(alpha * scale, 3)})`;
  }
  // A faint tint of a custom property over nothing (a chip's ground, a
  // slider's track): a neutral gray at twice the strength. The tint is nearly
  // always the text color, near black on a light sheet and near white on a
  // dark one, and gray at 2p over either ground lands where that color at p
  // would. Its hue is lost; the shape stays visible.
  const faint = (pct, other) => literal(other)?.[3] === 0 && pct < 50;
  if (faint(pa * scale, b.color)) return `rgba(128,128,128,${round(Math.min(1, (2 * pa * scale) / 100), 3)})`;
  if (faint(pb * scale, a.color)) return `rgba(128,128,128,${round(Math.min(1, (2 * pb * scale) / 100), 3)})`;
  return wa >= 0.5 ? a.color : b.color;
}

/** Every color-mix() in `css` replaced (innermost first). */
export function legacyCss(css) {
  let out = '';
  let from = 0;
  for (;;) {
    const at = css.indexOf('color-mix(', from);
    if (at < 0) return out + css.slice(from);
    const open = at + 'color-mix'.length;
    const end = closing(css, open);
    if (end < 0) return out + css.slice(from);
    const inner = legacyCss(css.slice(open + 1, end));
    const resolved = resolve(inner);
    out += css.slice(from, at) + (resolved ?? `color-mix(${inner})`);
    from = end + 1;
  }
}

/** The legacy sheet's file name beside the modern one: wall-boot.js derives it the same way. */
export const legacyName = (fileName) => fileName.replace(/\.css$/, '.legacy.css');

/**
 * Vite plugin: emit `<the runtime's stylesheet>.legacy.css` beside it. Not
 * named in index.html, so a modern screen never loads it and the start-up
 * budget does not count it (scripts/check-bundle-budget.mjs caps it alone).
 */
export function legacyStylesheet() {
  return {
    name: 'homeframe-legacy-css',
    apply: 'build',
    // After Vite's own CSS plugin has put the stylesheet in the bundle.
    enforce: 'post',
    generateBundle(_options, bundle) {
      for (const asset of Object.values(bundle)) {
        if (asset.type !== 'asset' || !asset.fileName.endsWith('.css')) continue;
        const source = typeof asset.source === 'string' ? asset.source : new TextDecoder().decode(asset.source);
        this.emitFile({ type: 'asset', fileName: legacyName(asset.fileName), source: legacyCss(source) });
      }
    },
  };
}
