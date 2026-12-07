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
 * `node tools/i18n-languages.js` (in frontend/) prints each language's
 * coverage; `--json` prints the manifest itself.
 */

import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = import.meta.dirname ?? dirname(fileURLToPath(import.meta.url));
/** The catalogs' folder. */
export const I18N = resolve(HERE, '..', 'src', 'i18n');
/** The module the manifest is imported as (src/core/i18n.js). */
export const VIRTUAL_ID = 'virtual:homeframe/languages';
const RESOLVED_ID = `\0${VIRTUAL_ID}`;
const SURFACES = ['screens', 'admin'];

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
  const files = [];
  const single = join(dir, locale, `${surface}.json`);
  if (existsSync(single)) files.push(single);
  const folder = join(dir, locale, surface);
  if (existsSync(folder) && statSync(folder).isDirectory()) {
    for (const name of readdirSync(folder).filter((entry) => entry.endsWith('.json')).sort()) files.push(join(folder, name));
  }
  return files;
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
    languages[tag] = entry;
  }
  return { source: 'en-US', messages, languages };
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
      return id === VIRTUAL_ID ? RESOLVED_ID : null;
    },
    load(id) {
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
      const module = server.moduleGraph.getModuleById(RESOLVED_ID);
      if (module) server.moduleGraph.invalidateModule(module);
    },
  };
}

if (process.argv[1] && import.meta.filename === process.argv[1]) {
  const manifest = build();
  if (process.argv.includes('--json')) {
    process.stdout.write(serialize(manifest));
  } else {
    if (process.argv.includes('--write')) {
      console.log('The manifest is no longer written: every build and test makes it from the catalogs.');
    }
    for (const [tag, info] of Object.entries(manifest.languages)) {
      const pct = (surface) => `${surface} ${Math.round((100 * info[surface]) / (manifest.messages[surface] || 1))}%`;
      console.log(`${tag.padEnd(6)} ${info.dir}  ${SURFACES.map(pct).join('  ')}`);
    }
  }
}
