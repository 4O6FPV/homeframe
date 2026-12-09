/**
 * The hard-coded words scanner (docs/TRANSLATING.md): how many English
 * sentences each source file still holds outside a catalog.
 *
 * A heuristic, on purpose: a string literal (or a JSX text run) that reads as
 * words a person sees, at least two words with a capital first ("Turn off",
 * "Nothing playing"), outside comments, tests and the catalogs themselves.
 * Code-looking strings (class names, ids, selectors, URLs, units) do not match.
 * It is the same heuristic on both sides of the ratchet, so what it misses
 * it misses in the baseline too; what matters is that a file's count only
 * goes down (frontend/tools/i18n-scan.test.js, i18n-baseline.json beside it),
 * and that the baseline follows it down in the same commit: a count below its
 * baseline fails too, so the room a change made is never spent by the next.
 *
 * `node frontend/tools/i18n-scan.js` prints the counts; `--write` rewrites the
 * baseline to them (only ever to lower it: a raised count is a review
 * conversation, `--write --raise`).
 */

import { readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

// import.meta.dirname: vitest's jsdom does not give a file: URL here.
const HERE = import.meta.dirname ?? dirname(fileURLToPath(import.meta.url));
/** The frontend: what the paths in the baseline are relative to. */
const FRONTEND = join(HERE, '..');
/** The screens (src, and runtime: the boot page around them) and the admin. */
export const ROOTS = ['src', 'admin', 'runtime'];
export const BASELINE = join(HERE, 'i18n-baseline.json');

const SKIP_DIR = /(^|\/)(node_modules|i18n|harness|dist|e2e|vendor)(\/|$)/;
const SKIP_FILE = /(\.test\.|\.spec\.|\.d\.ts$|mock|fixture)/;

/** Words a person reads: a capital, a word, a space, another word. */
const WORDS = /[A-Z][a-z’']+[,.]?\s+[A-Za-z’']+/;
/** Looks like code, not words. */
const CODE = /^(https?:|\/|[.#][\w-]|[\w-]+\.[\w-]+\(|\s*$)|[{}<>=;]/;

/** A string or a comment, whichever starts first: a comment's marks inside a string are the string's own. */
const STRING_OR_COMMENT = /'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|`(?:[^`\\]|\\.)*`|\/\*[\s\S]*?\*\/|(?<![:\\])\/\/[^\n]*/g;

function stripComments(src) {
  // Strings are read first and kept: `accept: 'image/*'` opens no block
  // comment (it used to, up to the next `*/` in the file, and the quotes left
  // on either side paired up wrongly), and a `//` in a URL string is no line
  // comment. Outside a string, a `//` after ':' is left alone (a URL in JSX text).
  return src.replace(STRING_OR_COMMENT, (m) => {
    if (m.startsWith('/*')) return m.replace(/[^\n]/g, ' ');
    if (m.startsWith('//')) return '';
    return m;
  });
}

/** The hard-coded sentences in one file's source. */
export function sentencesIn(src, { jsx = false } = {}) {
  const code = stripComments(src);
  const found = [];
  const literal = /'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`/g;
  for (let m; (m = literal.exec(code));) {
    const s = m[1] ?? m[2] ?? m[3] ?? '';
    // A template's words between its ${…} parts count too.
    const plain = s.replace(/\$\{[^}]*\}/g, ' ');
    if (WORDS.test(plain) && !CODE.test(plain)) found.push(s.slice(0, 80));
  }
  if (jsx) {
    // JSX text: between a tag's > and the next <, not inside braces.
    const text = />([^<>{}]*[A-Za-z][^<>{}]*)</g;
    for (let m; (m = text.exec(code));) {
      const s = m[1].replace(/\s+/g, ' ').trim();
      if (WORDS.test(s)) found.push(s.slice(0, 80));
    }
  }
  return found;
}

function walk(dir, out) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    const rel = relative(FRONTEND, path);
    if (statSync(path).isDirectory()) {
      if (!SKIP_DIR.test(rel)) walk(path, out);
    } else if (/\.(js|ts|tsx)$/.test(name) && !SKIP_FILE.test(name)) {
      out.push(rel);
    }
  }
  return out;
}

/** `{ file: count }` for every source file that holds any. */
export function scan() {
  const counts = {};
  for (const root of ROOTS) {
    for (const rel of walk(join(FRONTEND, root), [])) {
      const n = sentencesIn(readFileSync(join(FRONTEND, rel), 'utf8'), { jsx: rel.endsWith('.tsx') }).length;
      if (n) counts[rel] = n;
    }
  }
  return Object.fromEntries(Object.entries(counts).sort(([a], [b]) => a.localeCompare(b)));
}

if (process.argv[1] && import.meta.filename === process.argv[1]) {
  const counts = scan();
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  if (process.argv.includes('--write')) {
    const before = JSON.parse(readFileSync(BASELINE, 'utf8'));
    const raised = Object.entries(counts).filter(([f, n]) => n > (before.files?.[f] ?? 0));
    if (raised.length && !process.argv.includes('--raise')) {
      console.error('i18n-scan: these files hold more hard-coded words than the baseline; use t() (docs/TRANSLATING.md)');
      for (const [f, n] of raised) console.error(`  ${f}: ${before.files?.[f] ?? 0} -> ${n}`);
      process.exit(1);
    }
    const lowered = Object.entries(before.files ?? {}).filter(([f, n]) => (counts[f] ?? 0) < n);
    for (const [f, n] of lowered) console.log(`  ${f}: ${n} -> ${counts[f] ?? 0}`);
    writeFileSync(BASELINE, `${JSON.stringify({ total, files: counts }, null, 1)}\n`);
  }
  console.log(`${total} hard-coded sentences in ${Object.keys(counts).length} files`);
}
