/**
 * The runtime stylesheet, read as one text.
 *
 * `runtime/runtime.css` is an @import index: its rules live in the files
 * under `runtime/css/`, in cascade order, so that parallel work on the dock,
 * a tile and a page can each edit its own file instead of one twelve-
 * thousand-line sheet. A browser resolves those imports itself wherever the
 * source tree is served as written, and Vite inlines them at build time into
 * one asset. What neither covers is everything that reads the sheet as TEXT:
 * the design-rules pins, the palette-sync check, the admin's class-collision
 * test, the cascade analyzer, the night probes that pour the sheet into a
 * synthetic page. They come through here and get the imports inlined the
 * same way, so each still sees the one sheet it always saw and none has to
 * know how the sheet is filed. `runtime-css.test.js` holds that door: nothing
 * else may open the entry or a part by path, because a reader that did would
 * pin a fraction of the cascade and stay green.
 */
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

/** The entry the panel links and the admin imports. */
export const RUNTIME_CSS_PATH = resolve(
  dirname(fileURLToPath(import.meta.url)), '..', 'runtime', 'runtime.css',
);

/**
 * One `@import './file.css';` on a line of its own (group 2 is the file;
 * group 1 is set for an on-demand part, below). The newline is part of
 * the match so the imported file takes the line's place exactly: the inlined
 * text is the parts concatenated byte for byte, with the entry's own comments
 * between them.
 */
const IMPORT_LINE = /^(\/\* on demand: )?@import\s+(?:url\()?['"]([^'"]+)['"]\)?\s*;(?: \*\/)?[ \t]*(?:\r?\n|$)/gm;

/*
 * `/* on demand: @import './file.css'; *\/` on a line of its own: a part the
 * start-up sheet does not carry. A feature's code links it when that code
 * loads (src/core/lazy.js lazySheet; issue 201), and Vite and the browser see
 * a comment. It is read here where it is named, so the pins and lints cover it
 * as they did when it was imported; `onDemandCssFiles` says which parts they
 * are. In a browser such a part comes after the whole sheet, not at this
 * place: runtime-css.test.js keeps later parts from depending on the
 * difference.
 */

/**
 * Walk the entry, replacing each import line with the file it names.
 *
 * `segments` is the sheet in runs of text, each tagged with the file it came
 * from and the line it starts on there; `files` is every file imported, in
 * the order it was reached, one entry per import so a file pulled in twice
 * shows twice.
 */
function inline(entry) {
  const segments = [];
  const files = [];
  const onDemand = [];
  const walk = (file, chain, later = false) => {
    if (chain.includes(file)) {
      throw new Error(`runtime.css imports itself: ${[...chain, file].join(' -> ')}`);
    }
    if (chain.length) files.push(file);
    if (later) onDemand.push(file);
    const text = readFileSync(file, 'utf8');
    let cursor = 0;
    let line = 1;
    const advance = (end, keep) => {
      const piece = text.slice(cursor, end);
      if (keep && piece) segments.push({ file, line, text: piece });
      line += piece.split('\n').length - 1;
      cursor = end;
    };
    for (const match of text.matchAll(IMPORT_LINE)) {
      advance(match.index, true);
      walk(resolve(dirname(file), match[2]), [...chain, file], later || Boolean(match[1]));
      advance(match.index + match[0].length, false);
    }
    advance(text.length, true);
  };
  walk(entry, []);
  return { segments, files, onDemand };
}

/**
 * The sheet as the browser sees it: every @import replaced by the file it
 * names, recursively and in order. A plain stylesheet with no imports comes
 * back as itself, so the cascade analyzer can point this at any file.
 *
 * @param {string} [entry] Defaults to the runtime's entry.
 * @returns {string}
 */
export function readRuntimeCss(entry = RUNTIME_CSS_PATH) {
  const css = inline(entry).segments.map((segment) => segment.text).join('');
  // An import the inliner could not read is one the browser would still
  // honor: the readers would be pinning a sheet with a file missing from it.
  const left = css.match(/^@import\b.*$/m);
  if (left) throw new Error(`readRuntimeCss could not inline: ${left[0]}`);
  return css;
}

/**
 * Every file the entry pulls in, in import order, the entry itself excluded.
 *
 * @param {string} [entry]
 * @returns {string[]} Absolute paths, one per import.
 */
export function runtimeCssFiles(entry = RUNTIME_CSS_PATH) {
  return inline(entry).files;
}

/**
 * The parts a screen fetches on demand rather than at start (the entry's
 * `on demand:` lines), in the order they are named. A subset of
 * `runtimeCssFiles`.
 *
 * @param {string} [entry]
 * @returns {string[]} Absolute paths.
 */
export function onDemandCssFiles(entry = RUNTIME_CSS_PATH) {
  return inline(entry).onDemand;
}

/**
 * The sheet in pieces, for anything that has to say where a line came from.
 *
 * @param {string} [entry]
 * @returns {{ file: string, line: number, text: string }[]}
 */
export function runtimeCssSegments(entry = RUNTIME_CSS_PATH) {
  return inline(entry).segments;
}

/**
 * A finder for which file, and which line of it, a line of the inlined sheet
 * came from. One read of the tree, however many lines are asked about: the
 * cascade analyzer prints hundreds of them under --all, and each would
 * otherwise inline the whole sheet again.
 *
 * A line number on the entry would point at nothing but an @import, so a
 * report that names lines names them here instead.
 *
 * @param {string} [entry]
 * @returns {(line: number) => { file: string, line: number }} Takes a 1-based
 *   line in the text `readRuntimeCss` returns.
 */
export function runtimeCssLocator(entry = RUNTIME_CSS_PATH) {
  // Each segment's span of lines in the inlined text, so a lookup walks
  // eighty-odd numbers rather than splitting half a megabyte again.
  const spans = [];
  let at = 1;
  for (const segment of inline(entry).segments) {
    const newlines = segment.text.split('\n').length - 1;
    spans.push({ file: segment.file, line: segment.line, from: at, to: at + newlines });
    at += newlines;
  }
  const end = at;
  return (line) => {
    for (const [index, span] of spans.entries()) {
      const last = index === spans.length - 1;
      if (line < span.to || (last && line <= span.to)) {
        return { file: span.file, line: span.line + (line - span.from) };
      }
    }
    throw new RangeError(`line ${line} is past the end of the inlined sheet (${end} lines)`);
  };
}

/**
 * Which file, and which line of it, one line of the inlined sheet came from.
 * For many lines, hold a `runtimeCssLocator` instead of asking this each time.
 *
 * @param {number} line 1-based, in the text `readRuntimeCss` returns.
 * @param {string} [entry]
 * @returns {{ file: string, line: number }}
 */
export function whereInRuntimeCss(line, entry = RUNTIME_CSS_PATH) {
  return runtimeCssLocator(entry)(line);
}

/**
 * The sheet with the window's color tokens read as the literals they stand
 * for (tokens/root.css: every `--hd-win-*` default is exactly the value its
 * rule spelled before themes). A pin written against the drawn value ("the
 * night pill is rgba(255, 170, 80, .5)") keeps pinning the un-themed window;
 * themes/window.css re-points the tokens, which the theme checks cover.
 */
export function resolveWindowTokens(text, entry = RUNTIME_CSS_PATH) {
  const root = readFileSync(resolve(dirname(entry), 'css', 'tokens', 'root.css'), 'utf8');
  const values = new Map();
  for (const m of root.matchAll(/^\s*(--hd-(?:win-[\w-]+|on-media)):\s*([^;]+);/gm)) {
    if (!values.has(m[1])) values.set(m[1], m[2].trim());
  }
  const sub = (s) => s.replace(/var\((--hd-(?:win-[\w-]+|on-media))\)/g, (all, name) => (values.has(name) ? sub(values.get(name)) : all));
  return sub(text);
}
