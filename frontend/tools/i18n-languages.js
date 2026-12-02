/**
 * The languages manifest (docs/TRANSLATING.md): frontend/src/i18n/languages.json
 * lists every language the screens and the admin have words for, with its
 * direction and how many of English's messages each of its catalogs holds.
 * The admin's language pickers read it (a partial language shows its
 * coverage), and the server accepts exactly these languages
 * (backend/homeframe/core/locale.py CATALOGS; a backend test holds the two the
 * same).
 *
 * `node tools/i18n-languages.js` (in frontend/) prints it; `--write` rewrites
 * it. frontend/tools/i18n-languages.test.js fails when it is stale: run
 * `--write` after adding a language or translating more of one, and commit the
 * manifest with the catalog.
 */

import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = import.meta.dirname ?? dirname(fileURLToPath(import.meta.url));
const I18N = join(HERE, '..', 'src', 'i18n');
export const MANIFEST = join(I18N, 'languages.json');
const SURFACES = ['screens', 'admin'];

// The same table as core/i18n.js RTL_LANGUAGES (a language's direction).
const RTL = new Set(['ar', 'he', 'iw', 'fa', 'ur', 'ps', 'sd', 'ug', 'yi', 'ckb', 'dv']);
// Languages whose own digits can be chosen over Intl's default for the bare
// language: a second picker entry, `<tag>-u-nu-<system>` (docs/TRANSLATING.md).
const NATIVE_DIGITS = { ar: 'arab', fa: 'arabext', ur: 'arabext' };

function read(locale, surface) {
  const file = join(I18N, locale, `${surface}.json`);
  return existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : null;
}

/** How many of English's ids `catalog` holds as a string. */
function covered(english, catalog) {
  if (!catalog) return 0;
  return Object.keys(english).filter((id) => typeof catalog[id] === 'string').length;
}

/** The manifest as it should be now. */
export function build() {
  const english = Object.fromEntries(SURFACES.map((surface) => [surface, read('en', surface) ?? {}]));
  const messages = Object.fromEntries(SURFACES.map((surface) => [surface, Object.keys(english[surface]).length]));
  const languages = {
    // US English is the catalogs' own language; British English is made from
    // it sentence by sentence (core/spelling.js), so both hold every message.
    'en-US': { dir: 'ltr', ...messages },
    'en-GB': { dir: 'ltr', ...messages, derived: true },
  };
  const folders = readdirSync(I18N, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && entry.name !== 'en')
    .map((entry) => entry.name)
    .sort();
  for (const tag of folders) {
    const lang = tag.split('-')[0].toLowerCase();
    const entry = { dir: RTL.has(lang) ? 'rtl' : 'ltr' };
    for (const surface of SURFACES) entry[surface] = covered(english[surface], read(tag, surface));
    if (NATIVE_DIGITS[lang]) entry.digits = NATIVE_DIGITS[lang];
    languages[tag] = entry;
  }
  return { source: 'en-US', messages, languages };
}

export function serialize(manifest) {
  return `${JSON.stringify(manifest, null, 1)}\n`;
}

if (process.argv[1] && import.meta.filename === process.argv[1]) {
  const manifest = build();
  if (process.argv.includes('--write')) writeFileSync(MANIFEST, serialize(manifest));
  for (const [tag, info] of Object.entries(manifest.languages)) {
    const pct = (surface) => `${surface} ${Math.round((100 * info[surface]) / (manifest.messages[surface] || 1))}%`;
    console.log(`${tag.padEnd(6)} ${info.dir}  ${SURFACES.map(pct).join('  ')}`);
  }
}
