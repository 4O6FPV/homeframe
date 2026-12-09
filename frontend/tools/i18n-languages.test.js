/**
 * The languages manifest (tools/i18n-languages.js) is made from the catalogs
 * at build and test time: the generator counts each catalog's coverage and
 * gives each language its direction, and the plugin serves exactly that to
 * src/core/i18n.js.
 */
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import {
  androidNames, build, catalogFiles, COVERAGE_VIRTUAL_ID, coverage, coverageData, describe as describeCoverage, einkWords, I18N,
  languagesPlugin, MIN_SCREENS, problems, serialize, share, VIRTUAL_ID,
} from './i18n-languages.js';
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

describe('the screens\' words that load on demand', () => {
  it('each have a loader for the other languages, so a counted translation is shown', () => {
    const SRC = join(I18N, '..');
    const sources = [];
    const walk = (dir) => {
      for (const entry of readdirSync(dir, { withFileTypes: true })) {
        if (entry.isDirectory()) { if (entry.name !== 'i18n') walk(join(dir, entry.name)); } else if (entry.name.endsWith('.js') && !entry.name.endsWith('.test.js')) sources.push(readFileSync(join(dir, entry.name), 'utf8'));
      }
    };
    walk(SRC);
    const code = sources.join('\n');
    const names = readdirSync(join(I18N, 'en')).filter((name) => name.endsWith('.json') && name !== 'demo.json').map((name) => name.slice(0, -5));
    expect(names).toContain('speaker');
    const unloaded = names.filter((name) => !new RegExp(`import\\.meta\\.glob\\(\\['(\\.\\./)+i18n/\\*/${name}\\.json'`).test(code));
    expect(unloaded).toEqual([]);
  });
});

describe('translation coverage per language and surface', () => {
  /** A repository with the apps' resources and the e-ink words. */
  function repo() {
    const root = mkdtempSync(join(tmpdir(), 'hf-repo-'));
    made.push(root);
    const res = (module, folder, xml) => {
      const dir = join(root, 'tv-app', module, 'src', 'main', 'res', folder);
      mkdirSync(dir, { recursive: true });
      writeFileSync(join(dir, 'strings.xml'), xml);
    };
    res('app', 'values', '<resources><string name="a">A</string><string name="b">B</string><string name="skip" translatable="false">x</string></resources>');
    res('app', 'values-ar', '<resources><string name="a">أ</string></resources>');
    res('tablet', 'values', '<resources><string name="a">A</string><plurals name="n"><item quantity="one">1</item></plurals></resources>');
    const eink = join(root, 'backend', 'homeframe', 'eink');
    mkdirSync(eink, { recursive: true });
    writeFileSync(join(eink, 'words.py'), [
      'WORDS: dict[str, dict[str, str]] = {', '    "en": {', '        "home": "Home",', '        "today": "Today",', '    },',
      '    "ar": {', '        "home": "المنزل",', '    },', '}', '',
    ].join('\n'));
    return root;
  }

  it('counts every surface, with the screens as every file beside screens.json but the demo', () => {
    const dir = catalogs({
      en: { screens: { 'window.a': 'A', 'window.b': 'B' }, calendar: { c: 'C' }, doorbell: { d: 'D' }, demo: { 'demo.x': 'X' }, admin: { 'admin.x.y': 'Y' } },
      ar: { screens: { 'window.a': 'أ' }, calendar: { c: 'ج' }, admin: { 'admin.x.y': 'ي' } },
    });
    const report = coverage(dir, repo());
    expect(report.languages['en-GB']).toMatchObject({ derived: true, screens: { have: 4, total: 4 }, tv: { have: 2, total: 2 } });
    const ar = report.languages.ar;
    expect(ar.screens).toMatchObject({ have: 2, total: 4, missing: { window: 1, doorbell: 1 } });
    expect(ar.admin).toMatchObject({ have: 1, total: 1 });
    expect(ar.tv).toMatchObject({ have: 1, total: 2 });
    expect(ar.tablet).toMatchObject({ have: 0, total: 2 });
    expect(ar.eink).toMatchObject({ have: 1, total: 2, missing: { eink: 1 } });
    expect(coverageData(report).languages.ar).toEqual({ screens: 0.5, admin: 1, tv: 0.5, tablet: 0, eink: 0.5 });
    expect(describeCoverage(report)).toContain('50%');
  });

  it('says a surface it cannot see as not measured', () => {
    const dir = catalogs({ en: { screens: { a: 'A' }, admin: {} }, de: { screens: { a: 'A' } } });
    const report = coverage(dir, join(tmpdir(), 'hf-no-such-repo'));
    expect(report.languages.de.tv).toBeNull();
    expect(report.languages.de.eink).toBeNull();
    expect(coverageData(report).languages.de.tv).toBeNull();
    expect(share(report.languages.de.tv)).toBeNull();
    expect(describeCoverage(report)).toContain('n/a');
  });

  it('reads Android names and the e-ink table', () => {
    expect(androidNames('<string name="a">x</string><string name="b" translatable="false">y</string><plurals name="p"/><string-array name="s">')).toEqual(['a', 'p', 's']);
    expect(einkWords('X = 1\nWORDS: dict = {\n    "en": {\n        "a": "A",\n        "b-c": "B",\n    },\n    "pt-BR": {\n        "a": "x",\n    },\n}\nOTHER = {\n    "zz": {\n        "q": 1,\n')).toEqual({ en: ['a', 'b-c'], 'pt-BR': ['a'] });
  });

  it('names the groups of the missing words when a listed language falls under the minimum', () => {
    const english = {};
    for (let i = 0; i < 10; i += 1) english[`home.${i}`] = 'x';
    for (let i = 0; i < 10; i += 1) english[`menu.${i}`] = 'x';
    const dir = catalogs({ en: { screens: english, admin: {} }, de: { screens: { 'home.0': 'x', 'home.1': 'x', 'home.2': 'x' } } });
    const found = problems(coverage(dir, repo()));
    expect(found).toHaveLength(1);
    expect(found[0]).toMatch(/^de: the screens' words are 15% translated \(3 of 20\)/);
    expect(found[0]).toContain('menu (10), home (7)');
    expect(problems(coverage(catalogs({ en: { screens: { a: 'A' }, admin: {} } }), repo()))).toEqual([]);
  });

  it('holds every language listed today to the minimum', () => {
    expect(problems(coverage())).toEqual([]);
    expect(MIN_SCREENS).toBeGreaterThan(0.5);
  });

  it('serves the coverage as a module of its own through the plugin', () => {
    const dir = catalogs({ en: { screens: { a: 'A' }, admin: { x: 'X' } }, de: { admin: { x: 'X' } } });
    const plugin = languagesPlugin({ dir });
    const resolved = plugin.resolveId(COVERAGE_VIRTUAL_ID);
    expect(resolved).toBeTruthy();
    expect(resolved).not.toBe(plugin.resolveId(VIRTUAL_ID));
    const data = JSON.parse(plugin.load.call({}, resolved).replace(/^export default /, '').replace(/;\s*$/, ''));
    expect(data.minScreens).toBe(MIN_SCREENS);
    expect(data.languages.de).toMatchObject({ screens: 0, admin: 1 });
  });
});
