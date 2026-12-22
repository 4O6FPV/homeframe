/**
 * The languages manifest (docs/TRANSLATING.md): every language the screens and
 * the admin have words for, with its direction and how many of English's
 * messages each of its catalogs holds. The admin's language pickers read it (a
 * partial language shows its coverage), and the server accepts exactly these
 * languages (backend/homeframe/core/languages.py CATALOGS; a backend test holds
 * the two the same from the catalog folders).
 *
 * It is made from the catalogs (frontend/src/i18n/<tag>/; English's admin
 * words are a folder of files, one per feature) whenever something
 * builds or tests the frontend, never committed: `languagesPlugin()` below
 * serves it as the module `virtual:homeframe/languages`, and every Vite config
 * (the runtime, the admin, the crawl page, the demo) and vitest's use the
 * plugin. A committed copy went stale with each new English string and failed
 * the next merge (issue 78).
 *
 * The same module is the single source of truth for translation coverage per
 * language and surface (`coverage()` below; docs/TRANSLATING.md, "Coverage"):
 * the screens (screens.json and the words beside it that load on demand), the
 * admin, the TV app, the tablet app (their strings.xml) and the e-ink faces
 * (backend/homeframe/eink/words.py). The admin's language page reads it as the
 * lazy module `virtual:homeframe/coverage`, and CI runs `--check`.
 *
 * `node tools/i18n-languages.js` (in frontend/) prints each language's
 * coverage; `--json` prints the manifest itself, `--coverage` the coverage per
 * surface (with `--json` as data), `--check` fails when a listed language's
 * screens fall under MIN_SCREENS.
 */

import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { basename, dirname, join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = import.meta.dirname ?? dirname(fileURLToPath(import.meta.url));
/** The catalogs' folder. */
export const I18N = resolve(HERE, '..', 'src', 'i18n');
/** The module the manifest is imported as (src/core/i18n.js). */
export const VIRTUAL_ID = 'virtual:homeframe/languages';
const RESOLVED_ID = `\0${VIRTUAL_ID}`;
const SURFACES = ['screens', 'admin'];
/** The repository's root, where the Android apps and the e-ink words are. */
const REPO = resolve(HERE, '..', '..');
/** Every surface coverage is counted for. */
export const COVERAGE_SURFACES = ['screens', 'admin', 'tv', 'tablet', 'eink'];
/** The Vite module the admin's language page imports lazily. */
export const COVERAGE_VIRTUAL_ID = 'virtual:homeframe/coverage';
const COVERAGE_RESOLVED_ID = `\0${COVERAGE_VIRTUAL_ID}`;
/**
 * The least share of the screens' words a language must have to be listed
 * (offered in the pickers and accepted by the server). Arabic, the one listed
 * language, holds all of them today; 75% leaves room for English to grow
 * before a listed language must catch up.
 */
export const MIN_SCREENS = 0.75;
/** The file whose presence says a language's catalogs are machine translations (docs/TRANSLATING.md). */
export const MACHINE_MARKER = 'MACHINE-TRANSLATED.md';
/** Catalog files in a language's folder that are not a screen's words. */
const NOT_SCREENS = new Set(['admin', 'demo']);

// The same table as core/i18n.js RTL_LANGUAGES (a language's direction).
const RTL = new Set(['ar', 'he', 'iw', 'fa', 'ur', 'ps', 'sd', 'ug', 'yi', 'ckb', 'dv']);
// Languages whose own digits can be chosen over Intl's default for the bare
// language: a second picker entry, `<tag>-u-nu-<system>` (docs/TRANSLATING.md).
const NATIVE_DIGITS = { ar: 'arab', fa: 'arabext', ur: 'arabext' };

/**
 * The files a catalog is made of: `<surface>.json`, or one file per feature in
 * a `<surface>/` folder (English's admin words: src/i18n/en/admin.ts), by name.
 */
export function catalogFiles(dir, locale, surface) {
  if (surface === 'screens') return screenFiles(dir, locale);
  const files = [];
  const single = join(dir, locale, `${surface}.json`);
  if (existsSync(single)) files.push(single);
  const folder = join(dir, locale, surface);
  if (existsSync(folder) && statSync(folder).isDirectory()) {
    for (const name of readdirSync(folder).filter((entry) => entry.endsWith('.json')).sort()) files.push(join(folder, name));
  }
  return files;
}

/**
 * The screens' words: screens.json, and the files beside it that a page or a
 * card loads on demand (calendar, now playing, doorbell, meals), by name. Each
 * needs a loader beside the code that says its words (`registerCatalogLoaders`
 * over each language's copy of the file), or a translation of it is counted and
 * never shown.
 */
function screenFiles(dir, locale) {
  const folder = join(dir, locale);
  if (!existsSync(folder) || !statSync(folder).isDirectory()) return [];
  return readdirSync(folder)
    .filter((name) => name.endsWith('.json') && !NOT_SCREENS.has(name.slice(0, -5)))
    .sort((a, b) => (a === 'screens.json' ? -1 : b === 'screens.json' ? 1 : a.localeCompare(b)))
    .map((name) => join(folder, name));
}

function read(dir, locale, surface) {
  const files = catalogFiles(dir, locale, surface);
  if (!files.length) return null;
  return Object.assign({}, ...files.map((file) => JSON.parse(readFileSync(file, 'utf8'))));
}

/** How many of English's ids `catalog` holds as a string. */
function covered(english, catalog) {
  if (!catalog) return 0;
  return Object.keys(english).filter((id) => typeof catalog[id] === 'string').length;
}

/** The manifest of the catalogs in `dir` (the frontend's own by default). */
export function build(dir = I18N) {
  const english = Object.fromEntries(SURFACES.map((surface) => [surface, read(dir, 'en', surface) ?? {}]));
  const messages = Object.fromEntries(SURFACES.map((surface) => [surface, Object.keys(english[surface]).length]));
  const languages = {
    // US English is the catalogs' own language; British English is made from
    // it sentence by sentence (core/spelling.js), so both hold every message.
    'en-US': { dir: 'ltr', ...messages },
    'en-GB': { dir: 'ltr', ...messages, derived: true },
  };
  const folders = readdirSync(dir, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && entry.name !== 'en')
    .map((entry) => entry.name)
    .sort();
  for (const tag of folders) {
    const lang = tag.split('-')[0].toLowerCase();
    const entry = { dir: RTL.has(lang) ? 'rtl' : 'ltr' };
    for (const surface of SURFACES) entry[surface] = covered(english[surface], read(dir, tag, surface));
    if (NATIVE_DIGITS[lang]) entry.digits = NATIVE_DIGITS[lang];
    // A marker file in the folder: machine-translated, no native speaker has read it yet.
    if (existsSync(join(dir, tag, MACHINE_MARKER))) entry.machine = true;
    languages[tag] = entry;
  }
  return { source: 'en-US', messages, languages };
}

// ---- Coverage per language and surface -------------------------------------

/** The group an id belongs to, for saying where the missing words are. */
function groupOf(id, surface, file) {
  if (surface === 'admin') return id.split('.').slice(0, 2).join('.');
  const name = basename(file, '.json');
  return name === 'screens' ? id.split('.')[0] : name;
}

/** Read a catalog as `{ id: message }` and `{ id: file }` (for groups). */
function readWithFiles(dir, locale, surface) {
  const words = {};
  const files = {};
  for (const file of catalogFiles(dir, locale, surface)) {
    for (const [id, message] of Object.entries(JSON.parse(readFileSync(file, 'utf8')))) {
      words[id] = message;
      files[id] = file;
    }
  }
  return { words, files };
}

/** `{ total, have, missing: { group: count } }` of `catalog` against English's `ids` (id -> group). */
function tally(ids, has) {
  const missing = {};
  let have = 0;
  for (const [id, group] of Object.entries(ids)) {
    if (has(id)) have += 1;
    else missing[group] = (missing[group] ?? 0) + 1;
  }
  return { have, total: Object.keys(ids).length, missing };
}

/** The ids of the Android string resources in `xml` that people read (not translatable="false"). */
export function androidNames(xml) {
  const names = [];
  const pattern = /<(string|plurals|string-array)\b([^>]*)>/g;
  let match;
  while ((match = pattern.exec(xml))) {
    if (/translatable\s*=\s*"false"/.test(match[2])) continue;
    const name = /name\s*=\s*"([^"]+)"/.exec(match[2]);
    if (name) names.push(name[1]);
  }
  return names;
}

/** The res folder suffix Android uses for `tag`: ar -> ar, pt-BR -> pt-rBR. */
function androidSuffix(tag) {
  const [lang, region] = tag.split('-');
  return region ? `${lang}-r${region.toUpperCase()}` : lang;
}

/** The names in `values[-suffix]/strings.xml` (the base language's when the region has none). */
function androidCatalog(res, tag) {
  const names = new Set();
  const tries = [androidSuffix(tag), tag.split('-')[0]];
  for (const suffix of tries) {
    const file = join(res, `values-${suffix}`, 'strings.xml');
    if (existsSync(file)) {
      for (const name of androidNames(readFileSync(file, 'utf8'))) names.add(name);
    }
  }
  return names;
}

/** The e-ink face's words per language, read from `words.py`'s WORDS table. */
export function einkWords(source) {
  const out = {};
  let language = null;
  let inTable = false;
  for (const line of source.split('\n')) {
    if (/^WORDS\b.*=\s*\{\s*$/.test(line)) { inTable = true; continue; }
    if (!inTable) continue;
    if (/^\}/.test(line)) break;
    const lang = /^ {4}"([A-Za-z-]+)":\s*\{\s*$/.exec(line);
    if (lang) { language = lang[1]; out[language] = []; continue; }
    const key = /^ {8}"([^"]+)":/.exec(line);
    if (key && language) out[language].push(key[1]);
  }
  return out;
}

/** The languages' tags in `dir` besides English, then US and British English. */
function listedTags(dir) {
  const folders = readdirSync(dir, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && entry.name !== 'en')
    .map((entry) => entry.name)
    .sort();
  return ['en-US', 'en-GB', ...folders];
}

/**
 * Coverage of every language in `dir` on every surface:
 * `{ surfaces, languages: { tag: { derived?, screens: { have, total, missing }, ... } } }`.
 * `root` is the repository (the apps' resources, the e-ink words); a surface
 * whose source is not there (a Docker build of the frontend alone) is `null`
 * for every language.
 */
export function coverage(dir = I18N, root = REPO) {
  const english = {};
  const ids = {};
  for (const surface of SURFACES) {
    english[surface] = readWithFiles(dir, 'en', surface);
    ids[surface] = Object.fromEntries(Object.keys(english[surface].words)
      .map((id) => [id, groupOf(id, surface, english[surface].files[id])]));
  }
  const apps = {
    tv: join(root, 'tv-app', 'app', 'src', 'main', 'res'),
    tablet: join(root, 'tv-app', 'tablet', 'src', 'main', 'res'),
  };
  for (const [surface, res] of Object.entries(apps)) {
    const file = join(res, 'values', 'strings.xml');
    apps[surface] = existsSync(file) ? { res, ids: Object.fromEntries(androidNames(readFileSync(file, 'utf8')).map((n) => [n, n])) } : null;
  }
  const einkFile = join(root, 'backend', 'homeframe', 'eink', 'words.py');
  const eink = existsSync(einkFile) ? einkWords(readFileSync(einkFile, 'utf8')) : null;
  const einkIds = eink?.en ? Object.fromEntries(eink.en.map((key) => [key, 'eink'])) : null;

  const languages = {};
  for (const tag of listedTags(dir)) {
    const derived = tag === 'en-US' || tag === 'en-GB';
    const entry = derived ? { derived: true } : {};
    for (const surface of SURFACES) {
      if (derived) { entry[surface] = tally(ids[surface], () => true); continue; }
      const { words } = readWithFiles(dir, tag, surface);
      entry[surface] = tally(ids[surface], (id) => typeof words[id] === 'string');
    }
    for (const surface of ['tv', 'tablet']) {
      const app = apps[surface];
      if (!app) { entry[surface] = null; continue; }
      const names = derived ? null : androidCatalog(app.res, tag);
      entry[surface] = tally(app.ids, (id) => derived || names.has(id));
    }
    if (!einkIds) entry.eink = null;
    else {
      const have = new Set(derived ? eink.en : (eink[tag] ?? eink[tag.split('-')[0]] ?? []));
      entry.eink = tally(einkIds, (id) => have.has(id));
    }
    languages[tag] = entry;
  }
  return { surfaces: COVERAGE_SURFACES, minScreens: MIN_SCREENS, languages };
}

/** `0.84` of a surface's coverage, or null when it was not measured. */
export function share(surface) {
  return surface && surface.total ? surface.have / surface.total : surface ? 1 : null;
}

/**
 * What stops a language from being listed: the languages whose screens' words
 * fall under MIN_SCREENS, each with where its missing words are. An empty list
 * means every listed language is covered.
 */
export function problems(report) {
  const out = [];
  for (const [tag, info] of Object.entries(report.languages)) {
    if (info.derived) continue;
    const screens = info.screens;
    if (share(screens) >= report.minScreens) continue;
    const groups = Object.entries(screens.missing).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    const where = groups.slice(0, 8).map(([group, count]) => `${group} (${count})`).join(', ');
    out.push(`${tag}: the screens' words are ${Math.round(100 * share(screens))}% translated (${screens.have} of ${screens.total}), `
      + `under the ${Math.round(100 * report.minScreens)}% a listed language needs. Missing: ${where}${groups.length > 8 ? ', ...' : ''}. `
      + `Translate them in frontend/src/i18n/${tag}/, or take the language out of the folder list (docs/TRANSLATING.md, "Coverage").`);
  }
  return out;
}

/** The report as a table, a line per language. */
export function describe(report) {
  const pct = (surface) => {
    const value = share(surface);
    return value === null ? 'n/a' : `${Math.round(100 * value)}%`;
  };
  const lines = [`${'language'.padEnd(9)}${report.surfaces.map((s) => s.padStart(8)).join('')}`];
  for (const [tag, info] of Object.entries(report.languages)) {
    lines.push(`${tag.padEnd(9)}${report.surfaces.map((s) => pct(info[s]).padStart(8)).join('')}${info.derived ? '  (made from US English)' : ''}`);
  }
  return lines.join('\n');
}

/** What the admin's language page needs: `{ tag: { surface: 0..1 | null } }`. */
export function coverageData(report) {
  const out = {};
  for (const [tag, info] of Object.entries(report.languages)) {
    out[tag] = Object.fromEntries(report.surfaces.map((surface) => [surface, share(info[surface])]));
  }
  return { minScreens: report.minScreens, languages: out };
}

export function serialize(manifest) {
  return `${JSON.stringify(manifest, null, 1)}\n`;
}

/** A catalog file whose change changes the manifest. */
function isCatalog(file, dir) {
  return file.startsWith(dir + sep) && file.endsWith('.json');
}

/**
 * The Vite (and vitest) plugin: `import manifest from 'virtual:homeframe/languages'`
 * is the manifest built from the catalogs at that moment. The dev server and a
 * watching vitest reload it when a catalog changes.
 */
export function languagesPlugin({ dir = I18N } = {}) {
  return {
    name: 'homeframe-languages',
    resolveId(id) {
      if (id === COVERAGE_VIRTUAL_ID) return COVERAGE_RESOLVED_ID;
      return id === VIRTUAL_ID ? RESOLVED_ID : null;
    },
    load(id) {
      if (id === COVERAGE_RESOLVED_ID) {
        return `export default ${JSON.stringify(coverageData(coverage(dir)))};\n`;
      }
      if (id !== RESOLVED_ID) return null;
      const manifest = build(dir);
      for (const tag of readdirSync(dir)) {
        for (const surface of SURFACES) {
          for (const file of catalogFiles(dir, tag, surface)) this.addWatchFile?.(file);
        }
      }
      return `export default ${JSON.stringify(manifest)};\n`;
    },
    handleHotUpdate({ file, server }) {
      if (!isCatalog(resolve(file), dir)) return;
      for (const virtual of [RESOLVED_ID, COVERAGE_RESOLVED_ID]) {
        const module = server.moduleGraph.getModuleById(virtual);
        if (module) server.moduleGraph.invalidateModule(module);
      }
    },
  };
}

if (process.argv[1] && import.meta.filename === process.argv[1]) {
  const args = process.argv.slice(2);
  if (args.includes('--check') || args.includes('--coverage')) {
    const report = coverage();
    if (args.includes('--json')) process.stdout.write(`${JSON.stringify(report, null, 1)}\n`);
    else console.log(describe(report));
    const found = problems(report);
    for (const line of found) console.error(`i18n coverage: ${line}`);
    if (args.includes('--check')) {
      if (!found.length) console.log(`i18n coverage ok: every listed language has at least ${Math.round(100 * MIN_SCREENS)}% of the screens' words.`);
      process.exit(found.length ? 1 : 0);
    }
  } else {
    const manifest = build();
    if (args.includes('--json')) {
      process.stdout.write(serialize(manifest));
    } else {
      if (args.includes('--write')) {
        console.log('The manifest is no longer written: every build and test makes it from the catalogs.');
      }
      for (const [tag, info] of Object.entries(manifest.languages)) {
        const pct = (surface) => `${surface} ${Math.round((100 * info[surface]) / (manifest.messages[surface] || 1))}%`;
        console.log(`${tag.padEnd(6)} ${info.dir}  ${SURFACES.map(pct).join('  ')}`);
      }
    }
  }
}
