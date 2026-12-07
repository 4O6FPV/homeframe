/**
 * The admin's English catalog is one file per feature (admin.ts beside this,
 * docs/TRANSLATING.md): `admin/<group>.json` holds the ids that start
 * `admin.<group>.` and no others, no id is written twice, and what the admin
 * registers is exactly the files merged. The languages manifest counts every
 * other language's admin catalog against the same merged catalog, and each of
 * those translates only ids it holds.
 */
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { basename, dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import adminWords from './admin';
import { build, catalogFiles, I18N } from '../../../tools/i18n-languages.js';

const here = dirname(fileURLToPath(import.meta.url));
const folder = join(here, 'admin');
const names = readdirSync(folder).sort();
const text = Object.fromEntries(names.map((name) => [name, readFileSync(join(folder, name), 'utf8')]));

/** Every admin catalog in another language, by its folder's locale. */
const TRANSLATED = Object.fromEntries(
  Object.entries(import.meta.glob(['../*/admin.json', '!../en/**'], { eager: true, import: 'default' }))
    .map(([path, messages]) => [path.split('/').at(-2), /** @type {Record<string, string>} */ (messages)]),
);

/** The ids a part file writes, one per line, duplicates kept (JSON.parse would drop them). */
function written(source) {
  return [...source.matchAll(/^\s*("(?:[^"\\]|\\.)*")\s*:/gm)].map((match) => JSON.parse(match[1]));
}

describe('the admin catalog, one file per feature', () => {
  it('is a folder of JSON files and nothing else, with no single admin.json beside it', () => {
    expect(names.length).toBeGreaterThan(0);
    for (const name of names) expect(name).toMatch(/^[A-Za-z][A-Za-z0-9]*\.json$/);
    // Two names that differ only by case are one file on a Mac or Windows checkout.
    expect(new Set(names.map((name) => name.toLowerCase())).size).toBe(names.length);
    // A branch cut before the split still adds its words to en/admin.json: move
    // them to the file for their feature (docs/TRANSLATING.md).
    expect(existsSync(join(here, 'admin.json')), 'i18n/en/admin.json is back: move its ids into i18n/en/admin/<group>.json').toBe(false);
  });

  for (const name of names) {
    const group = basename(name, '.json');
    it(`${name} holds admin.${group}.* messages and nothing else`, () => {
      const messages = JSON.parse(text[name]);
      const ids = Object.keys(messages);
      expect(ids.length).toBeGreaterThan(0);
      for (const id of ids) {
        expect(id.startsWith(`admin.${group}.`), `${id} belongs in admin/${id.split('.')[1]}.json`).toBe(true);
        expect(typeof messages[id], id).toBe('string');
      }
      // Written once in its own file (a second copy would silently win).
      expect(written(text[name]).sort()).toEqual([...ids].sort());
    });
  }

  it('defines no id in two files', () => {
    const owner = new Map();
    for (const name of names) {
      for (const id of written(text[name])) {
        expect(owner.get(id) ?? name, id).toBe(name);
        owner.set(id, name);
      }
    }
  });

  it('is, merged, exactly what the admin registers and what the languages manifest counts', () => {
    const merged = Object.assign({}, ...names.map((name) => JSON.parse(text[name])));
    expect(adminWords).toEqual(merged);
    expect(catalogFiles(I18N, 'en', 'admin')).toEqual(names.map((name) => join(folder, name)));
    expect(build(I18N).messages.admin).toBe(Object.keys(merged).length);
  });

  for (const [name, messages] of Object.entries(TRANSLATED)) {
    it(`${name}: translates only ids the merged English catalog holds, and is counted against it`, () => {
      const ids = Object.keys(messages);
      for (const id of ids) expect(id in adminWords, `${name}: ${id}`).toBe(true);
      expect(build(I18N).languages[name].admin).toBe(ids.filter((id) => typeof messages[id] === 'string').length);
    });
  }
});
