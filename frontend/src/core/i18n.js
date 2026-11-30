/**
 * Words in the house's language (docs/TRANSLATING.md).
 *
 * Every sentence a screen or the admin says lives in a catalog, keyed by a
 * stable id, and is written in a small subset of ICU MessageFormat:
 *
 *   {name}                                   a value, put in as it is
 *   {count, plural, =0 {none} one {# light} other {# lights}}
 *   {kind, select, door {Door} window {Window} other {Opening}}
 *   {level, number} {level, number, percent}  Intl.NumberFormat
 *   {at, date, short|medium|long|full}       Intl.DateTimeFormat (dateStyle)
 *   {at, time, short}                        Intl.DateTimeFormat (timeStyle)
 *   '{'  ''                                  a literal brace, a literal quote
 *
 * Plural categories come from Intl.PluralRules for the locale, so a language
 * with "few" and "many" (Polish, Arabic) chooses its own; `#` in a branch is
 * the number, formatted for the locale.
 *
 * A string value put in a sentence is a name someone gave something more
 * often than not ("{room} is warm"), so it is isolated (core/format.js
 * isolate) when it holds right-to-left letters: the sentence around it never
 * reorders.
 *
 * Missing words never show as an id: the active locale, then its language
 * ("pt-BR" -> "pt"), then English, then the id itself (a test catches that).
 *
 * `en-XA` is the pseudo-locale: every catalog sentence with its letters
 * accented and padded by a third, in brackets, so a crawl at `?locale=en-XA`
 * shows at a glance what was never put through a catalog (plain English) and
 * what overflows when a language runs long.
 */

import { isolate } from './format.js';
import screens from '../i18n/en/screens.json';

const catalogs = new Map(); // locale -> { id: message }
const parsed = new Map(); // `${locale}\u0000${id}` -> parsed message
let locale = 'en';
const PSEUDO = 'en-XA';

/** Add (or extend) a locale's catalog. Later ids win. */
export function registerCatalog(name, messages) {
  catalogs.set(name, { ...(catalogs.get(name) ?? {}), ...messages });
  for (const key of [...parsed.keys()]) if (key.startsWith(`${name}\u0000`)) parsed.delete(key);
}

/** The locale words are said in now. */
export function getLocale() {
  return locale;
}

/** Say words in this locale from now on (an unknown one falls back, see `t`). */
export function setLocale(next) {
  // A tag Intl does not take ("en_US", a typo in a kiosk's address) is English,
  // not a screen whose every plural throws.
  let tag = 'en';
  if (typeof next === 'string' && next.trim()) {
    try {
      tag = next.trim() === PSEUDO ? PSEUDO : Intl.getCanonicalLocales(next.trim())[0] ?? 'en';
    } catch {
      tag = 'en';
    }
  }
  locale = tag;
}

/** The locale Intl formats numbers, dates and plurals for (the pseudo-locale formats as English). */
function intlLocale() {
  return locale === PSEUDO ? 'en' : locale;
}

function lookup(id) {
  const chain = [locale === PSEUDO ? 'en' : locale];
  const lang = chain[0].split('-')[0];
  if (lang !== chain[0]) chain.push(lang);
  if (!chain.includes('en')) chain.push('en');
  for (const name of chain) {
    const message = catalogs.get(name)?.[id];
    if (typeof message === 'string') return { name, message };
  }
  return null;
}

/**
 * The sentence `id`, with `values` put in.
 *
 * @param {string} id  a catalog id, such as 'window.lights.on'
 * @param {Record<string, unknown>} [values]
 */
export function t(id, values = {}) {
  const found = lookup(id);
  if (!found) return id;
  const key = `${found.name}\u0000${id}`;
  let ast = parsed.get(key);
  if (!ast) {
    ast = parse(found.message);
    parsed.set(key, ast);
  }
  const marked = locale === PSEUDO;
  let out;
  try {
    out = render(ast, values, null, marked);
  } catch {
    // A translated message that cannot render (a bad date style, say) says
    // the English one rather than take the screen down.
    const english = catalogs.get('en')?.[id];
    return english && found.name !== 'en' ? render(parse(english), values, null, false) : id;
  }
  return marked ? pseudo(out) : out;
}

/** True when the catalogs hold `id` (for tests and the scanner). */
export function hasMessage(id) {
  return lookup(id) !== null;
}

/** Every id in a locale's catalog. */
export function catalogIds(name = 'en') {
  return Object.keys(catalogs.get(name) ?? {});
}

// --- formatting ------------------------------------------------------------

const cache = new Map();
function cached(kind, options, make) {
  const key = `${kind}|${intlLocale()}|${JSON.stringify(options)}`;
  if (!cache.has(key)) cache.set(key, make());
  return cache.get(key);
}

/** A number in the locale's own digits and separators. */
export function formatNumber(value, options = {}) {
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value ?? '');
  return cached('n', options, () => new Intl.NumberFormat(intlLocale(), options)).format(n);
}

/** A date (and/or time) in the locale's own order and words. */
export function formatDate(value, options = { dateStyle: 'medium' }) {
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return String(value ?? '');
  return cached('d', options, () => new Intl.DateTimeFormat(intlLocale(), options)).format(d);
}

/** "Alex, Sam and Robin": a list joined the locale's way (Intl.ListFormat). */
export function formatList(items, options = { type: 'conjunction' }) {
  const list = (items ?? []).map(String);
  if (typeof Intl.ListFormat !== 'function') return list.join(', ');
  // The house's English writes "A, B and C": en-GB's list, not en-US's.
  const tag = intlLocale() === 'en' ? 'en-GB' : intlLocale();
  return cached('l', options, () => new Intl.ListFormat(tag, options)).format(list);
}

/** The plural category the locale gives `n` ("one", "few", "other"…). */
export function pluralOf(n, options = {}) {
  return cached('p', options, () => new Intl.PluralRules(intlLocale(), options)).select(Number(n));
}

// --- the ICU subset: parse -------------------------------------------------

/*
 * A message parses into a list of parts: a string, `{ arg }` (a value),
 * `{ arg, type, style }` (number/date/time), or `{ arg, type: 'plural' |
 * 'select', branches: { key: parts } }`. `#` inside a plural branch is
 * `{ hash: true }`.
 */
export function parse(message) {
  let i = 0;
  const src = String(message);

  function text(inPlural) {
    const parts = [];
    let buf = '';
    while (i < src.length) {
      const ch = src[i];
      if (ch === "'") {
        if (src[i + 1] === "'") { buf += "'"; i += 2; continue; }
        const end = src.indexOf("'", i + 1);
        if (end > i + 1 && /[{}#]/.test(src[i + 1])) { buf += src.slice(i + 1, end); i = end + 1; continue; }
        buf += ch; i += 1; continue;
      }
      if (ch === '{') {
        if (buf) { parts.push(buf); buf = ''; }
        i += 1;
        parts.push(argument(inPlural));
        continue;
      }
      if (ch === '}') break;
      if (ch === '#' && inPlural) {
        if (buf) { parts.push(buf); buf = ''; }
        parts.push({ hash: true });
        i += 1;
        continue;
      }
      buf += ch;
      i += 1;
    }
    if (buf) parts.push(buf);
    return parts;
  }

  function word() {
    while (/\s/.test(src[i] ?? '')) i += 1;
    const start = i;
    while (i < src.length && !/[\s,{}]/.test(src[i])) i += 1;
    return src.slice(start, i);
  }

  function skipSpace() {
    while (/\s/.test(src[i] ?? '')) i += 1;
  }

  function expect(ch) {
    skipSpace();
    if (src[i] !== ch) throw new SyntaxError(`i18n: expected "${ch}" at ${i} in ${JSON.stringify(src)}`);
    i += 1;
  }

  function argument(inPlural = false) {
    const arg = word();
    skipSpace();
    if (src[i] === '}') { i += 1; return { arg }; }
    expect(',');
    const type = word();
    skipSpace();
    if (type === 'plural' || type === 'select') {
      expect(',');
      const branches = {};
      let offset = 0;
      for (;;) {
        skipSpace();
        if (src[i] === '}') { i += 1; break; }
        const key = word();
        if (type === 'plural' && key.startsWith('offset:')) { offset = Number(key.slice(7)) || 0; continue; }
        expect('{');
        // `#` in a select inside a plural is still the plural's number.
        branches[key] = text(type === 'plural' || inPlural);
        expect('}');
      }
      if (!branches.other) throw new SyntaxError(`i18n: ${type} without "other" in ${JSON.stringify(src)}`);
      return { arg, type, branches, offset };
    }
    let style = null;
    if (src[i] === ',') { i += 1; style = word(); }
    expect('}');
    return { arg, type, style };
  }

  const out = text(false);
  if (i < src.length) throw new SyntaxError(`i18n: unbalanced "}" at ${i} in ${JSON.stringify(src)}`);
  return out;
}

// --- render ------------------------------------------------------------------

const NUMBER_STYLES = {
  integer: { maximumFractionDigits: 0 },
  percent: { style: 'percent' },
};

function render(parts, values, hashValue, marked = false) {
  let out = '';
  for (const part of parts) {
    if (typeof part === 'string') { out += part; continue; }
    if (part.hash) { out += formatNumber(hashValue); continue; }
    const value = values?.[part.arg];
    if (!part.type) {
      const said = typeof value === 'number' ? formatNumber(value) : isolate(value ?? '');
      // The pseudo-locale leaves what was put in as it is (pseudo below).
      out += marked ? `${KEEP}${said}${KEPT}` : said;
      continue;
    }
    if (part.type === 'number') { out += formatNumber(value, NUMBER_STYLES[part.style] ?? {}); continue; }
    if (part.type === 'date') { out += formatDate(value, { dateStyle: part.style || 'medium' }); continue; }
    if (part.type === 'time') { out += formatDate(value, { timeStyle: part.style || 'short' }); continue; }
    if (part.type === 'plural') {
      const n = Number(value) - part.offset;
      const branch = part.branches[`=${Number(value)}`] ?? part.branches[pluralOf(n)] ?? part.branches.other;
      out += render(branch, values, n, marked);
      continue;
    }
    if (part.type === 'select') {
      out += render(part.branches[String(value)] ?? part.branches.other, values, hashValue, marked);
      continue;
    }
    out += String(value ?? '');
  }
  return out;
}

// --- the pseudo-locale -------------------------------------------------------

// Private-use marks around a value put in, for the pseudo-locale only; never shown.
const KEEP = '\uE000';
const KEPT = '\uE001';

const ACCENTS = {
  a: 'á', b: 'ƀ', c: 'ç', d: 'ð', e: 'é', f: 'ƒ', g: 'ĝ', h: 'ĥ', i: 'í', j: 'ĵ', k: 'ķ', l: 'ĺ', m: 'ɱ',
  n: 'ñ', o: 'ó', p: 'þ', q: 'ǫ', r: 'ŕ', s: 'š', t: 'ţ', u: 'ú', v: 'ṽ', w: 'ŵ', x: 'ẋ', y: 'ý', z: 'ž',
  A: 'Á', B: 'Ɓ', C: 'Ç', D: 'Ð', E: 'É', F: 'Ƒ', G: 'Ĝ', H: 'Ĥ', I: 'Í', J: 'Ĵ', K: 'Ķ', L: 'Ĺ', M: 'Ṁ',
  N: 'Ñ', O: 'Ó', P: 'Þ', Q: 'Ǫ', R: 'Ŕ', S: 'Š', T: 'Ţ', U: 'Ú', V: 'Ṽ', W: 'Ŵ', X: 'Ẋ', Y: 'Ý', Z: 'Ž',
};

/**
 * A rendered sentence in the pseudo-locale: accented, a third longer, in
 * brackets. What was put in (a name, a number) stays as it is.
 */
export function pseudo(text) {
  let out = '';
  let depth = 0;
  let letters = 0;
  for (const ch of String(text)) {
    if (ch === KEEP) { depth += 1; continue; }
    if (ch === KEPT) { depth = Math.max(0, depth - 1); continue; }
    if (!depth && ACCENTS[ch]) { out += ACCENTS[ch]; letters += 1; } else out += ch;
  }
  const pad = Math.ceil(letters / 3);
  return `[${out}${pad ? ` ${'~'.repeat(pad)}` : ''}]`;
}

// The screens' English is bundled here; the admin registers its own
// (admin/components/Shell.tsx), so a wall never carries the admin's words.
registerCatalog('en', screens);
