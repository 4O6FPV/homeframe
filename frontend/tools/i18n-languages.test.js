/**
 * The languages manifest (tools/i18n-languages.js) is made from the catalogs
 * at build and test time: the generator counts each catalog's coverage and
 * gives each language its direction, and the plugin serves exactly that to
 * src/core/i18n.js.
 */
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import { build, catalogFiles, I18N, languagesPlugin, serialize, VIRTUAL_ID } from './i18n-languages.js';
import { directionOf, LANGUAGES } from '../src/core/i18n.js';

const made = [];
afterEach(() => {
  for (const dir of made.splice(0)) rmSync(dir, { recursive: true, force: true });
});

/** A catalogs folder: { tag: { surface: messages } }. */
function catalogs(tree) {
  const dir = mkdtempSync(join(tmpdir(), 'hf-i18n-'));
  made.push(dir);
  for (const [tag, surfaces] of Object.entries(tree)) {
    mkdirSync(join(dir, tag));
    for (const [surface, messages] of Object.entries(surfaces)) {
      writeFileSync(join(dir, tag, `${surface}.json`), JSON.stringify(messages));
    }
  }
  return dir;
}

describe('the languages manifest generator', () => {
  it('counts each catalog against English, with its direction and digits', () => {
    const dir = catalogs({
      en: { screens: { a: 'A', b: 'B', c: 'C' }, admin: { x: 'X', y: 'Y' } },
      ar: { screens: { a: 'أ', b: 'ب', stale: 'gone from English' } },
      de: { screens: { a: 'A' }, admin: { x: 'X', y: { not: 'a string' } } },
    });
    expect(build(dir)).toEqual({
      source: 'en-US',
      messages: { screens: 3, admin: 2 },
      languages: {
        'en-US': { dir: 'ltr', screens: 3, admin: 2 },
        'en-GB': { dir: 'ltr', screens: 3, admin: 2, derived: true },
        ar: { dir: 'rtl', screens: 2, admin: 0, digits: 'arab' },
        de: { dir: 'ltr', screens: 1, admin: 1 },
      },
    });
  });

  it('follows a new English string with no file to regenerate', () => {
    const dir = catalogs({ en: { screens: { a: 'A' }, admin: {} }, ar: { screens: { a: 'أ' } } });
    expect(build(dir).languages.ar.screens).toBe(1);
    writeFileSync(join(dir, 'en', 'screens.json'), JSON.stringify({ a: 'A', b: 'B' }));
    const manifest = build(dir);
    expect(manifest.messages.screens).toBe(2);
    expect(manifest.languages['en-US'].screens).toBe(2);
    expect(manifest.languages.ar.screens).toBe(1);
  });

  it('reads a catalog kept as a folder of files, one per feature, as one catalog', () => {
    const dir = catalogs({ en: { screens: { a: 'A' } }, de: { admin: { 'admin.x.one': 'Eins', 'admin.y.one': 'Eins', stale: 'gone' } } });
    mkdirSync(join(dir, 'en', 'admin'));
    writeFileSync(join(dir, 'en', 'admin', 'x.json'), JSON.stringify({ 'admin.x.one': 'One', 'admin.x.two': 'Two' }));
    writeFileSync(join(dir, 'en', 'admin', 'y.json'), JSON.stringify({ 'admin.y.one': 'One' }));
    writeFileSync(join(dir, 'en', 'admin', 'notes.txt'), 'not a catalog');
    const manifest = build(dir);
    expect(manifest.messages.admin).toBe(3);
    expect(manifest.languages.de.admin).toBe(2);
    expect(catalogFiles(dir, 'en', 'admin')).toEqual([join(dir, 'en', 'admin', 'x.json'), join(dir, 'en', 'admin', 'y.json')]);
    const watched = [];
    const plugin = languagesPlugin({ dir });
    plugin.load.call({ addWatchFile: (file) => watched.push(file) }, plugin.resolveId(VIRTUAL_ID));
    expect(watched).toContain(join(dir, 'en', 'admin', 'y.json'));
    expect(watched).toContain(join(dir, 'de', 'admin.json'));
  });

  it('serves the manifest as a module through the plugin', () => {
    const dir = catalogs({ en: { screens: { a: 'A' }, admin: { x: 'X' } }, fa: { admin: { x: 'ایکس' } } });
    const plugin = languagesPlugin({ dir });
    const watched = [];
    const resolved = plugin.resolveId(VIRTUAL_ID);
    expect(resolved).toBeTruthy();
    expect(plugin.resolveId('./languages.json')).toBeNull();
    const code = plugin.load.call({ addWatchFile: (file) => watched.push(file) }, resolved);
    const manifest = JSON.parse(code.replace(/^export default /, '').replace(/;\s*$/, ''));
    expect(manifest).toEqual(build(dir));
    expect(manifest.languages.fa).toMatchObject({ dir: 'rtl', digits: 'arabext', screens: 0, admin: 1 });
    expect(watched).toContain(join(dir, 'fa', 'admin.json'));
    expect(plugin.load.call({}, 'something-else')).toBeNull();
  });

  it('serializes to stable JSON', () => {
    expect(serialize(build())).toBe(`${JSON.stringify(build(), null, 1)}\n`);
  });
});

describe('the languages core/i18n.js lists', () => {
  it('are the catalogs as they are now', () => {
    const manifest = build(I18N);
    expect(LANGUAGES.map((language) => language.tag)).toEqual(Object.keys(manifest.languages));
  });

  it('each have the direction core/i18n.js lays them out in', () => {
    for (const language of LANGUAGES) expect(language.dir).toBe(directionOf(language.tag));
  });

  it('list US English first, whole', () => {
    expect(LANGUAGES[0]).toMatchObject({ tag: 'en-US', dir: 'ltr', screens: 1, admin: 1 });
  });
});
