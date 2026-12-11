/**
 * The old-WebKit guard (issue 77, docs/BASIC-FACE.md): what the basic face's
 * three files (backend homeframe/pages/basic.html, basic.css, basic.js) may
 * use, checked from the files. The page is for Safari and WKWebView on iOS 12
 * to 15.3, which no browser in CI is, so the rules are held here instead:
 *
 *   - the script parses as ES5 (no let/const, arrows, template strings,
 *     classes, destructuring, async, modules), names no global an old WebKit
 *     lacks (fetch, Promise, Map, the observers, requestAnimationFrame is
 *     simply not on the list), and calls none of the newer methods ES5's
 *     grammar cannot rule out (`.includes(`, `.closest(`, `Object.assign(`);
 *   - the stylesheet uses none of: gap, clamp()/min()/max(), :is()/:where()/
 *     :has(), :focus-visible, logical properties, inset, aspect-ratio,
 *     color-mix() and the newer color functions, the dynamic viewport units,
 *     unprefixed sticky and backdrop-filter, @container, @layer, nesting;
 *   - the page loads no module and runs no inline script.
 *
 * frontend/tools/old-webkit.test.js runs it on the real files (and on samples
 * of each thing it must catch); `node tools/old-webkit.js` in frontend/ prints
 * what it finds and exits 1 when there is anything.
 */
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Linter } from 'eslint';

const HERE = import.meta.dirname ?? dirname(fileURLToPath(import.meta.url));
export const PAGES = join(HERE, '..', '..', 'backend', 'homeframe', 'pages');
export const FILES = { html: 'basic.html', css: 'basic.css', js: 'basic.js' };

/** The globals the script may name: what a browser had long before iOS 12. */
export const GLOBALS = [
  'window', 'document', 'location', 'navigator', 'XMLHttpRequest',
  'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval',
];

/** Calls ES5's grammar lets through and iOS 12 (or an ES5 engine) lacks. */
export const NEW_CALLS = [
  // ES2015 and later, on strings, arrays and objects.
  'includes', 'startsWith', 'endsWith', 'padStart', 'padEnd', 'repeat', 'trimStart', 'trimEnd',
  'replaceAll', 'matchAll', 'find', 'findIndex', 'findLast', 'findLastIndex', 'fill', 'flat',
  'flatMap', 'at', 'copyWithin', 'entries', 'values', 'codePointAt', 'normalize',
  // DOM conveniences newer than the page's floor, or absent from it.
  'closest', 'matches', 'append', 'prepend', 'replaceWith', 'replaceChildren', 'before', 'after',
  'toggleAttribute', 'getAttributeNames', 'scrollTo', 'animate', 'attachShadow',
  'setPointerCapture', 'releasePointerCapture', 'requestSubmit', 'showModal',
];
const NEW_STATICS = [
  'Object.assign', 'Object.entries', 'Object.values', 'Object.fromEntries', 'Object.hasOwn',
  'Array.from', 'Array.of', 'Number.isFinite', 'Number.isInteger', 'Number.isNaN',
  'Number.parseFloat', 'Number.parseInt', 'Math.trunc', 'Math.sign', 'String.raw',
  'structuredClone', 'queueMicrotask', 'requestIdleCallback',
];
const NEW_EVENTS = /['"](pointer(down|up|move|cancel|enter|leave|over|out)|beforeinput|scrollend)['"]/;

function withoutComments(source) {
  return source.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/(^|[^:'"\\])\/\/[^\n]*/g, (m, lead) => lead + ' '.repeat(m.length - lead.length));
}

function lineOf(source, index) {
  return source.slice(0, index).split('\n').length;
}

/** What in `source` an ES5-only WebKit could not run: `["line 3: ..."]`. */
export function scriptProblems(source) {
  const out = [];
  const messages = new Linter().verify(source, [{
    files: ['**/*.js'],
    languageOptions: {
      ecmaVersion: 5,
      sourceType: 'script',
      globals: Object.fromEntries(GLOBALS.map((name) => [name, 'readonly'])),
    },
    rules: { 'no-undef': 'error' },
  }], { filename: 'basic.js' });
  for (const m of messages) out.push(`line ${m.line}: ${m.message}`);
  const code = withoutComments(source);
  const calls = new RegExp(`\\.(${NEW_CALLS.join('|')})\\s*\\(`, 'g');
  for (const m of code.matchAll(calls)) out.push(`line ${lineOf(code, m.index)}: .${m[1]}() is newer than ES5 or iOS 12`);
  for (const name of NEW_STATICS) {
    const at = code.search(new RegExp(`\\b${name.replace('.', '\\.')}\\s*\\(`));
    if (at >= 0) out.push(`line ${lineOf(code, at)}: ${name}() is newer than ES5 or iOS 12`);
  }
  const event = NEW_EVENTS.exec(code);
  if (event) out.push(`line ${lineOf(code, event.index)}: ${event[0]} (no Pointer Events before iOS 13)`);
  return out;
}

/** [pattern, what it is]: each is something WebKit on iOS 12 does not draw. */
export const CSS_DENY = [
  [/(^|[\s;{])(row-|column-|grid-)?gap\s*:/, 'gap (flex gap needs iOS 14.5): use margins'],
  [/\b(clamp|min|max)\s*\(/, 'clamp()/min()/max() (iOS 13.4, 11.3): a px value under a vmin one'],
  [/:(is|where|has)\s*\(/, ':is()/:where()/:has()'],
  [/:focus-visible/, ':focus-visible (iOS 15.4)'],
  [/\b(margin|padding|border|inset|scroll-margin|scroll-padding)-(inline|block)\b/, 'logical properties (iOS 14.5): left/right, with a [dir="rtl"] rule'],
  [/\bborder-(start|end)-(start|end)-radius\b/, 'logical corner radii'],
  [/(^|[\s;{])(inline|block)-size\s*:|(min|max)-(inline|block)-size\s*:/, 'inline-size/block-size'],
  [/(^|[\s;{])inset\s*:/, 'inset (iOS 14.5): top/right/bottom/left'],
  [/\baspect-ratio\s*:/, 'aspect-ratio (iOS 15)'],
  [/\b(color-mix|oklch|oklab|lab|lch|hwb|color)\s*\(/, 'color-mix() and the newer color functions: hex or rgba()'],
  [/\d(dvh|svh|lvh|dvw|svw|lvw|cqw|cqh|cqi|cqb)\b/, 'dynamic viewport and container units'],
  [/position\s*:\s*sticky/, 'unprefixed position: sticky (iOS 13)'],
  [/(^|[\s;{])backdrop-filter\s*:/, 'unprefixed backdrop-filter'],
  [/@(container|layer|property|scope)\b/, '@container/@layer/@property/@scope'],
  [/overflow(-[xy])?\s*:\s*clip/, 'overflow: clip (iOS 16)'],
  [/[{;]\s*&/, 'nesting'],
  [/@media[^{]*\([^)]*[<>]=?/, 'media query range syntax'],
];

/** What in `css` iOS 12 would not draw: `["line 12: gap ..."]`. */
export function cssProblems(css) {
  const code = withoutComments(css);
  const out = [];
  code.split('\n').forEach((line, index) => {
    for (const [pattern, what] of CSS_DENY) {
      if (pattern.test(line)) out.push(`line ${index + 1}: ${what}`);
    }
  });
  return out;
}

/** The page itself: nothing a module-less, bundle-less browser cannot load. */
export function htmlProblems(html) {
  const out = [];
  if (/type\s*=\s*["']?module/i.test(html)) out.push('a module script: iOS 12 runs it, the page must not depend on one');
  if (/<script(?![^>]*\bsrc=)(?![^>]*type="application\/json")[^>]*>/i.test(html)) out.push('an inline script (the CSP refuses it, and the ES5 check cannot see it)');
  if (/<link[^>]+rel=["']?(modulepreload|preload)/i.test(html)) out.push('a preload');
  if (/\sloading=|\sfetchpriority=|<dialog|<picture|<template/i.test(html)) out.push('markup newer than the page needs');
  if (/style=/.test(html)) out.push('an inline style: the stylesheet check cannot see it');
  return out;
}

/** Every problem in the three real files, as `["basic.css line 4: ..."]`. */
export function problems(dir = PAGES) {
  const read = (name) => readFileSync(join(dir, name), 'utf8');
  return [
    ...htmlProblems(read(FILES.html)).map((p) => `${FILES.html}: ${p}`),
    ...cssProblems(read(FILES.css)).map((p) => `${FILES.css} ${p}`),
    ...scriptProblems(read(FILES.js)).map((p) => `${FILES.js} ${p}`),
  ];
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const found = problems();
  for (const line of found) console.error(line);
  console.log(found.length ? `old-webkit: ${found.length} problem(s)` : 'old-webkit: the basic face is within what iOS 12 runs');
  process.exit(found.length ? 1 : 0);
}
