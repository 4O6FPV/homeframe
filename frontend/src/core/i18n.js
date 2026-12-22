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
 * The catalogs in i18n/en/ are US English ("en-US"; "en" is the same
 * catalog). British English ("en-GB", and the English of Ireland, Australia,
 * New Zealand and South Africa) is made from them, sentence by sentence, with
 * the spelling rules in core/spelling.js; a catalog registered as "en-GB"
 * wins over that for any id it holds.
 *
 * Missing words never show as an id: the active locale, then its language
 * ("pt-BR" -> "pt"), then US English, then the id itself (a test catches that).
 *
 * Every other language is one file per surface, i18n/<tag>/screens.json (and
 * the admin's i18n/<tag>/admin.json; its English is one file per feature,
 * i18n/en/admin/, merged by i18n/en/admin.ts), found when the bundle is built
 * (import.meta.glob) and fetched only when a screen first says that language:
 * a wall carries English, and the words of the one language it speaks.
 * Until they arrive it says English; `onWords` tells the runtime to redraw.
 *
 * `en-XA` is the pseudo-locale: every catalog sentence with its letters
 * accented and padded by a third, in brackets, so a crawl at `?locale=en-XA`
 * shows at a glance what was never put through a catalog (plain English) and
 * what overflows when a language runs long.
 */

import { watchPageText } from './dom.js';
import { isolate } from './format.js';
import { toBritish } from './spelling.js';
import screens from '../i18n/en/screens.json';
// Built from the catalogs by every build and test (tools/i18n-languages.js languagesPlugin).
import manifest from 'virtual:homeframe/languages';

const catalogs = new Map(); // locale -> { id: message }
const parsed = new Map(); // `${locale}\u0000${id}` -> parsed message
/** The catalogs' own language. */
export const SOURCE_LOCALE = 'en-US';
let locale = SOURCE_LOCALE;
const PSEUDO = 'en-XA';
/**
 * The right-to-left pseudo-locale (Android's name for it): the page laid out
 * right to left, every catalog sentence shown reversed between U+202E and
 * U+202C (what was put in stays readable), dates and numbers in US English.
 * A crawl at `?locale=ar-XB` finds a layout that does not mirror, and English
 * that no catalog holds (it reads forwards).
 */
export const PSEUDO_RTL = 'ar-XB';
/** Where English is spelled the British way: these get en-GB's words. */
const BRITISH_REGIONS = new Set(['GB', 'IE', 'AU', 'NZ', 'ZA']);
/**
 * Languages written right to left: the page mirrors (`dir="rtl"` on the root)
 * when the active locale's language is one of these, or its script is.
 * The server holds the same table (homeframe.core.languages RTL_LANGUAGES).
 */
export const RTL_LANGUAGES = new Set(['ar', 'he', 'iw', 'fa', 'ur', 'ps', 'sd', 'ug', 'yi', 'ckb', 'dv']);
const RTL_SCRIPTS = new Set(['Arab', 'Hebr', 'Thaa', 'Syrc', 'Nkoo', 'Adlm', 'Rohg']);

/**
 * The languages a house or a person can choose (the admin lists these), from
 * the languages manifest (tools/i18n-languages.js, made from the catalogs at
 * build and test time): each with its direction and how much of English its
 * screens and admin catalogs hold.
 *
 * `machine`: the words are machine translations no native speaker has read yet.
 *
 * @type {ReadonlyArray<{ tag: string, dir: 'ltr'|'rtl', screens: number, admin: number, digits?: string, machine?: boolean }>}
 */
export const LANGUAGES = Object.freeze(Object.entries(manifest.languages).map(([tag, info]) => Object.freeze({
  tag,
  dir: /** @type {'ltr'|'rtl'} */ (info.dir),
  screens: manifest.messages.screens ? info.screens / manifest.messages.screens : 1,
  admin: manifest.messages.admin ? info.admin / manifest.messages.admin : 1,
  ...(info.digits ? { digits: info.digits } : {}),
  ...(info.machine ? { machine: true } : {}),
})));
/** Their tags alone. */
export const LOCALES = LANGUAGES.map((language) => language.tag);

function catalogName(name) {
  // "en" is the source catalog: one catalog, two names.
  return name === 'en' ? SOURCE_LOCALE : name;
}

const loaders = new Map(); // locale -> [() => Promise<{ id: message }>]
const started = new Map(); // loader -> its promise
const wordsListeners = new Set();

/** Add (or extend) a locale's catalog. Later ids win. */
export function registerCatalog(name, messages) {
  const key = catalogName(name);
  catalogs.set(key, { ...(catalogs.get(key) ?? {}), ...messages });
  for (const cached of [...parsed.keys()]) {
    if (cached.startsWith(`${key}\u0000`) || (key === SOURCE_LOCALE && cached.startsWith('en-GB\u0000'))) parsed.delete(cached);
  }
}

/**
 * Catalogs to fetch when a language is first said: `import.meta.glob` output,
 * keyed by path, the locale being the file's folder (`../i18n/ar/screens.json`
 * is "ar"). The English folder is bundled, never fetched.
 *
 * @param {Record<string, () => Promise<unknown>>} found
 */
export function registerCatalogLoaders(found) {
  for (const [path, load] of Object.entries(found ?? {})) {
    const folder = path.split('/').at(-2) ?? '';
    let name;
    try {
      name = catalogName(Intl.getCanonicalLocales(folder)[0] ?? '');
    } catch {
      continue; // a folder that is not a language tag
    }
    if (!name || name === SOURCE_LOCALE) continue;
    const list = loaders.get(name) ?? [];
    if (!list.includes(load)) loaders.set(name, [...list, load]);
  }
}

/**
 * Fetch the catalogs `tag` reads from (itself, then its language), once each.
 * Resolves when they are registered; a catalog that fails to arrive (a wall
 * offline) leaves English and is tried again next time.
 *
 * @param {string} [tag]
 * @returns {Promise<void>}
 */
export function loadCatalogs(tag = locale) {
  const jobs = [];
  for (const name of chainFor(tag)) {
    for (const load of loaders.get(name) ?? []) {
      if (!started.has(load)) {
        started.set(load, Promise.resolve()
          .then(load)
          .then((messages) => {
            registerCatalog(name, /** @type {Record<string, string>} */ (messages));
            for (const listener of [...wordsListeners]) {
              try { listener(name); } catch { /* one listener never stops the rest */ }
            }
          })
          .catch(() => { started.delete(load); }));
      }
      jobs.push(started.get(load));
    }
  }
  return Promise.all(jobs).then(() => undefined);
}

/** Call `listener(locale)` each time a fetched catalog arrives; returns a stop function. */
export function onWords(listener) {
  wordsListeners.add(listener);
  return () => wordsListeners.delete(listener);
}

/** True when `tag` is English spelled the British way (en-GB, en-AU…). */
export function isBritish(tag) {
  const [lang, ...rest] = String(tag ?? '').split('-');
  return lang.toLowerCase() === 'en' && rest.some((part) => BRITISH_REGIONS.has(part.toUpperCase()));
}

/**
 * The locale to say things in: a person's own choice, then the house's, and
 * where that is "auto" (or unset), the device's own language when Homeframe
 * has words for it (British English) and US English otherwise. The device's
 * full tag is kept (en-AU, de-DE) so its dates and numbers are its own.
 *
 * @param {{ person?: string|null, house?: string|null, device?: readonly string[]|string|null }} choice
 */
export function resolveLocale({ person = null, house = null, device = null } = {}) {
  for (const chosen of [person, house]) {
    if (chosen && chosen !== 'auto') return chosen;
  }
  const asked = Array.isArray(device) ? device : device ? [device] : [];
  const first = asked.find((tag) => typeof tag === 'string' && tag.trim());
  if (!first) return SOURCE_LOCALE;
  try {
    const tag = Intl.getCanonicalLocales(first)[0];
    // A bare "en" says nothing about the house: US English.
    return tag && tag !== 'en' ? tag : SOURCE_LOCALE;
  } catch {
    return SOURCE_LOCALE;
  }
}

/** The browser's languages, or none (a test, a worker). */
export function deviceLocales() {
  try {
    if (typeof navigator === 'undefined') return [];
    return navigator.languages?.length ? [...navigator.languages] : navigator.language ? [navigator.language] : [];
  } catch {
    return [];
  }
}

/** The locale words are said in now. */
export function getLocale() {
  return locale;
}

/**
 * "rtl" when `tag` is written right to left (its language or its script),
 * else "ltr". The pseudo-locale `ar-XB` is right to left; `en-XA` is not.
 *
 * @param {string} [tag]
 * @returns {'ltr'|'rtl'}
 */
export function directionOf(tag = locale) {
  if (tag === PSEUDO_RTL) return 'rtl';
  if (tag === PSEUDO) return 'ltr';
  const parts = String(tag ?? '').split(/[-_]/);
  const lang = parts[0].toLowerCase();
  // A script subtag decides first: "az-Arab" is right to left, "ks-Deva" is not.
  // Only before the extensions: "ar-u-nu-latn" is Arabic with Western digits.
  const ext = parts.findIndex((part, i) => i > 0 && part.length === 1);
  const script = parts.slice(1, ext < 0 ? undefined : ext).find((part) => /^[A-Za-z]{4}$/.test(part));
  if (script) return RTL_SCRIPTS.has(script[0].toUpperCase() + script.slice(1).toLowerCase()) ? 'rtl' : 'ltr';
  return RTL_LANGUAGES.has(lang) ? 'rtl' : 'ltr';
}

/** True when the page is laid out right to left now (gestures, sliders, keys follow it). */
export function isRtl() {
  return documentDirection() === 'rtl';
}

/**
 * +1 when `key` moves forward along the reading direction, -1 back, 0 for any
 * other key: ArrowRight is forward left to right, ArrowLeft right to left (a
 * mirrored slider, tab list or row). Keys that move through time (a track's
 * timeline, which stays left to right) do not use this.
 *
 * @param {string} key  a KeyboardEvent.key
 */
export function inlineStep(key) {
  const forward = isRtl() ? 'ArrowLeft' : 'ArrowRight';
  const back = isRtl() ? 'ArrowRight' : 'ArrowLeft';
  return key === forward ? 1 : key === back ? -1 : 0;
}

const localeListeners = new Set();
let surface = 'screens';
let pageDir = 'ltr';

/**
 * Which catalog this page says its words from: 'screens' (a wall, a tablet, a
 * phone) or 'admin'. A right-to-left language whose catalog for this surface
 * holds no words yet leaves the page in English, left to right, with lang
 * "en": English mirrored, and read aloud in an Arabic voice, helps nobody.
 *
 * @param {'screens'|'admin'} name
 */
export function setSurface(name) {
  surface = name === 'admin' ? 'admin' : 'screens';
  markDocument();
}

/** How much of this surface's English `tag`'s catalog holds, 0..1 (the languages manifest). */
function coverage(tag) {
  const base = baseTag(tag);
  const lang = base.split('-')[0];
  const found = LANGUAGES.find((language) => language.tag === base)
    ?? LANGUAGES.find((language) => language.tag === (isTraditionalChinese(base) ? 'zh-Hant' : lang));
  return found ? found[surface] : 0;
}

/** The page's direction now: the language's, unless this surface has no words in it. */
function documentDirection() {
  if (locale === PSEUDO_RTL) return 'rtl';
  const dir = directionOf(locale);
  return dir === 'rtl' && coverage(locale) <= 0 ? 'ltr' : dir;
}

/** Call `listener(locale, dir)` each time the locale changes; returns a stop function. */
export function onLocale(listener) {
  localeListeners.add(listener);
  return () => localeListeners.delete(listener);
}

/**
 * The page's root says its language and direction: `lang` for the screen
 * reader's voice, hyphenation and the font's shaping; `dir` so the whole
 * layout (logical properties, flex and grid order) mirrors.
 */
function markDocument() {
  try {
    const root = typeof document !== 'undefined' ? document.documentElement : null;
    if (!root) return;
    const dir = documentDirection();
    pageDir = dir;
    // The pseudo-locales' words are English; so is a right-to-left language's
    // page while this surface has none of its words.
    const english = locale === PSEUDO || locale === PSEUDO_RTL || (dir !== directionOf(locale));
    const lang = english ? 'en' : baseTag(locale);
    if (root.getAttribute('lang') !== lang) root.setAttribute('lang', lang);
    if (root.getAttribute('dir') !== dir) root.setAttribute('dir', dir);
    // A board laid out right to left still says in English what no catalog
    // holds yet: each such sentence isolated left to right (core/dom.js
    // pageText). Not the admin: React keeps its own text, and the admin
    // isolates it at its own boundary (admin/hooks/usePageTextIsolation.ts).
    watchPageText(dir === 'rtl' && surface === 'screens');
  } catch {
    /* a page with no document (a worker, a test) */
  }
}

/** "ar-EG-u-nu-arab" -> "ar-EG": the tag without its Unicode extensions. */
function baseTag(tag) {
  try {
    return new Intl.Locale(tag).baseName;
  } catch {
    return String(tag).split('-u-')[0];
  }
}

/**
 * Say words in this locale from now on (an unknown one falls back, see `t`).
 * Returns when the locale's own catalogs, if it has any, have arrived.
 *
 * @returns {Promise<void>}
 */
export function setLocale(next) {
  // A tag Intl does not take ("en_US", a typo in a kiosk's address) is English,
  // not a screen whose every plural throws.
  let tag = SOURCE_LOCALE;
  if (typeof next === 'string' && next.trim()) {
    try {
      const asked = next.trim();
      tag = asked === PSEUDO || asked === PSEUDO_RTL ? asked : Intl.getCanonicalLocales(asked)[0] ?? SOURCE_LOCALE;
    } catch {
      tag = SOURCE_LOCALE;
    }
  }
  // Bare "en" is the source: US English.
  const was = locale;
  locale = tag === 'en' ? SOURCE_LOCALE : tag;
  markDocument();
  if (locale !== was) {
    const dir = directionOf(locale);
    for (const listener of [...localeListeners]) {
      try { listener(locale, dir); } catch { /* one listener never stops the rest */ }
    }
  }
  return loadCatalogs(locale);
}

/** The locale Intl formats numbers, dates and plurals for (the pseudo-locales format as US English). */
function intlLocale() {
  return locale === PSEUDO || locale === PSEUDO_RTL ? SOURCE_LOCALE : locale;
}

/**
 * The tag to hand `toLocaleDateString`, `Intl.DateTimeFormat` and friends:
 * the locale words are said in, never the browser's leftover default (a wall
 * Pi ships saying en-GB). "Monday, December 1" in US English.
 */
export function formatLocale() {
  return intlLocale();
}

/** Whether a Chinese tag is Traditional: the Hant script, or Taiwan, Hong Kong or Macau without a script. */
export function isTraditionalChinese(tag) {
  const parts = String(tag).split('-u-')[0].split('-');
  if (parts[0].toLowerCase() !== 'zh') return false;
  const script = parts.slice(1).find((part) => /^(Hant|Hans)$/i.test(part));
  if (script) return script.toLowerCase() === 'hant';
  return parts.slice(1).some((part) => /^(TW|HK|MO)$/i.test(part));
}

/** The catalogs `tag` reads from, in order: itself, en-GB for British English, its language, US English. */
function chainFor(tag) {
  // A Unicode extension ("ar-u-nu-arab": Arabic-Indic digits) changes the
  // formatting, never the words: the catalog is the tag without it.
  const active = tag === PSEUDO || tag === PSEUDO_RTL ? SOURCE_LOCALE : catalogName(String(tag).split('-u-')[0]);
  const chain = [active];
  const lang = active.split('-')[0];
  if (isBritish(active) && !chain.includes('en-GB')) chain.push('en-GB');
  // Traditional Chinese (zh-TW, zh-HK, zh-MO, zh-Hant-*) has its own catalog;
  // it never falls back to the Simplified one.
  if (isTraditionalChinese(active)) {
    if (active !== 'zh-Hant') chain.push('zh-Hant');
  } else if (lang !== active) chain.push(lang);
  if (!chain.includes(SOURCE_LOCALE)) chain.push(SOURCE_LOCALE);
  return chain;
}

function lookup(id) {
  for (const name of chainFor(locale)) {
    const message = catalogs.get(catalogName(name))?.[id];
    if (typeof message === 'string') return { name: catalogName(name), message };
    if (name === 'en-GB') {
      // British English: the US sentence, spelled the British way (parse below).
      const us = catalogs.get(SOURCE_LOCALE)?.[id];
      if (typeof us === 'string') return { name: 'en-GB', message: us, derived: true };
    }
  }
  return null;
}

/** A parsed message with every piece of its text (never an argument or a key) in British spelling. */
function britishParts(parts) {
  return parts.map((part) => {
    if (typeof part === 'string') return toBritish(part);
    if (part.branches) {
      const branches = {};
      for (const [key, branch] of Object.entries(part.branches)) branches[key] = britishParts(branch);
      return { ...part, branches };
    }
    return part;
  });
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
    if (found.derived) ast = britishParts(ast);
    parsed.set(key, ast);
  }
  const marked = locale === PSEUDO || locale === PSEUDO_RTL;
  let out;
  try {
    out = render(ast, values, null, marked);
  } catch {
    // A translated message that cannot render (a bad date style, say) says
    // the English one rather than take the screen down.
    const english = catalogs.get(SOURCE_LOCALE)?.[id];
    return english && found.name !== SOURCE_LOCALE ? render(parse(english), values, null, false) : id;
  }
  if (!marked) {
    // A sentence said in English (not translated yet) on a right-to-left
    // page: isolated left to right, so its full stop and its question mark
    // stay at its end rather than jumping to its start.
    const english = found.name === SOURCE_LOCALE || found.name === 'en-GB';
    return english && pageDir === 'rtl' ? `\u2066${out}\u2069` : out;
  }
  return locale === PSEUDO_RTL ? pseudoRtl(out) : pseudo(out);
}

/** True when the catalogs hold `id` (for tests and the scanner). */
export function hasMessage(id) {
  return lookup(id) !== null;
}

/** Every id in a locale's catalog. */
export function catalogIds(name = 'en') {
  return Object.keys(catalogs.get(catalogName(name)) ?? {});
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
  // The house's English writes "A, B and C", without the serial comma, in
  // either spelling: en-GB's list, not en-US's. A language with no catalog of
  // its own says English words, so its lists are English too ("and", not "und").
  const own = intlLocale();
  const tag = own.startsWith('en') || !hasCatalogFor(own) ? 'en-GB' : own;
  return cached('l', options, () => new Intl.ListFormat(tag, options)).format(list);
}

/** True when `tag` (or its language) has words of its own, not English. */
function hasCatalogFor(tag) {
  const lang = tag.split('-')[0];
  return [...catalogs.keys()].some((name) => name === tag || name.split('-')[0] === lang);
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

/**
 * A rendered sentence in the right-to-left pseudo-locale: its letters shown
 * reversed (U+202E ... U+202C) so a sentence from a catalog reads backwards and
 * one that never went through a catalog reads forwards. What was put in (a
 * name, a number) is isolated left to right and stays readable.
 */
export function pseudoRtl(text) {
  let out = '\u202E';
  for (const ch of String(text)) {
    if (ch === KEEP) out += '\u2066';
    else if (ch === KEPT) out += '\u2069';
    else out += ch;
  }
  return `${out}\u202C`;
}

// The screens' English is bundled here; the admin registers its own
// (admin/components/Shell.tsx), so a wall never carries the admin's words.
registerCatalog(SOURCE_LOCALE, screens);
// Every other language's screen words: one file per locale, each its own
// chunk, fetched by setLocale when a screen says that language.
registerCatalogLoaders(import.meta.glob(['../i18n/*/screens.json', '!../i18n/en/**'], { import: 'default' }));
