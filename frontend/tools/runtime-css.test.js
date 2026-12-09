/**
 * The split sheet is still one sheet.
 *
 * `runtime/runtime.css` is an @import index and every text reader goes
 * through `readRuntimeCss()`. Three ways that rots without a test failing:
 * an import the inliner does not take (the browser would still honor it, and
 * the pins would be checking a sheet with a file missing), a file added under
 * `runtime/css/` and never imported (rules on disk that no panel loads), and
 * a reader that opens the entry or one part by path and pins a fraction of
 * the cascade while staying green. Each is a tripwire here, and each reports
 * what it examined as well as what it found, so a census that matched nothing
 * cannot pass for the wrong reason.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, resolve, sep } from 'node:path';

import { describe, expect, it } from 'vitest';

import { RUNTIME_CSS_PATH, onDemandCssFiles, readRuntimeCss, runtimeCssFiles, whereInRuntimeCss } from './runtime-css.mjs';

const FRONTEND = resolve(import.meta.dirname, '..');
const PARTS_DIR = resolve(FRONTEND, 'runtime', 'css');

/** Every file under `dir`, recursively, skipping the directories named. */
function filesUnder(dir, skip, found = []) {
  for (const name of readdirSync(dir)) {
    if (skip.has(name)) continue;
    const path = join(dir, name);
    if (statSync(path).isDirectory()) filesUnder(path, skip, found);
    else found.push(path);
  }
  return found;
}

describe('the runtime stylesheet, inlined', () => {
  const css = readRuntimeCss();
  const parts = runtimeCssFiles();

  it('is the whole sheet, not the index', () => {
    // The dock and the tile live in different parts, far apart in the order.
    expect(css).toContain('.hd-dock__');
    expect(css).toContain('.hd-tile {');
    expect(css).not.toMatch(/^@import\b/m);
  });

  it('is the parts, and nothing but the parts', () => {
    // Eighty-one parts at the split (2026-09-25). A drop below sixty means the
    // entry stopped being read as an index, not that the sheet shrank.
    expect(parts.length).toBeGreaterThanOrEqual(60);
    const summed = parts.reduce((total, file) => total + readFileSync(file, 'utf8').length, 0);
    // Within one percent: the difference is the entry's own comments.
    expect(Math.abs(css.length - summed) / summed).toBeLessThan(0.01);
  });

  it('imports every file under runtime/css exactly once', () => {
    const onDisk = filesUnder(PARTS_DIR, new Set()).filter((path) => path.endsWith('.css')).sort();
    const imported = [...parts].sort();
    expect(imported, 'a part imported twice, or a file under css/ no import names').toEqual(onDisk);
    expect(new Set(parts).size).toBe(parts.length);
  });

  it('can say which part a line of the sheet came from', () => {
    const lines = css.split('\n');
    // Three lines far apart in the order: the tile, the dock, and the last.
    const probes = [
      lines.findIndex((line) => line.startsWith('.hd-tile {')),
      lines.findIndex((line) => line.startsWith('.hd-dock__')),
      lines.length - 2,
    ];
    for (const index of probes) {
      expect(index).toBeGreaterThan(0);
      const { file, line } = whereInRuntimeCss(index + 1);
      expect(file.startsWith(PARTS_DIR + sep)).toBe(true);
      expect(readFileSync(file, 'utf8').split('\n')[line - 1]).toBe(lines[index]);
    }
  });
});

describe('the parts a screen fetches on demand (issue 201)', () => {
  // `/* on demand: @import '...'; */` in the entry: not in the start-up sheet,
  // linked by a feature's code when that code loads (src/core/lazy.js).
  const parts = runtimeCssFiles();
  const onDemand = onDemandCssFiles();
  const name = (file) => file.slice(PARTS_DIR.length + 1).split(sep).join('/');
  const SRC = resolve(FRONTEND, 'src');
  const uncommented = (file) => readFileSync(file, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');

  it('names them, and the readers still read them where they are named', () => {
    expect(onDemand.map(name)).toEqual([
      'detail/entity-history.css',
      'faces/photoframe.css',
      'faces/ambient.css',
      'detail/entity-screen.css',
      'pages/music-face.css',
      'pages/media-center.css',
      'pages/media-start.css',
      'pages/recipes.css',
      'pages/meals.css',
      'pages/music-mode-screen.css',
    ]);
    for (const file of onDemand) expect(parts).toContain(file);
    const css = readRuntimeCss();
    expect(css).toContain('.hd-mm {');
    expect(css).toContain('.hd-recipes {');
    expect(css).toContain('.hd-meals {');
    expect(css).toContain('.hd-entity {');
    expect(css).toContain('.hd-history {');
    expect(css).toContain('.hd-photoframe {');
    expect(css).toContain('.hd-ambient {');
    expect(css).toContain('.hd-musicface {');
    expect(css).toContain('.hd-musicstart {');
    expect(css).toContain('.hd-mc {');
  });

  it('keeps them out of the sheet the build makes: the entry imports none of them', () => {
    // What Vite and a browser follow is an @import outside a comment.
    const entry = uncommented(RUNTIME_CSS_PATH);
    const imported = [...entry.matchAll(/@import\s+['"]\.\/css\/([^'"]+)['"]/g)].map((m) => m[1]);
    expect(imported.length).toBeGreaterThanOrEqual(60);
    for (const file of onDemand) expect(imported).not.toContain(name(file));
    expect(imported.length + onDemand.length).toBe(parts.length);
  });

  it('has each one linked by exactly one feature: a sheet beside its code, imported as a URL', () => {
    // src/pages/kitchen-pages.css @imports its parts; kitchen-pages.js links
    // it (`./kitchen-pages.css?url`). A part nothing links is rules no screen
    // ever gets.
    const sheets = filesUnder(SRC, new Set()).filter((path) => path.endsWith('.css'));
    const code = filesUnder(SRC, new Set()).filter((path) => path.endsWith('.js') && !path.endsWith('.test.js'));
    for (const file of onDemand) {
      const linking = sheets.filter((sheet) => [...uncommented(sheet).matchAll(/@import\s+['"]([^'"]+)['"]/g)]
        .some((m) => resolve(sheet, '..', m[1]) === file));
      expect(linking, `${name(file)} is imported by one sheet under src/`).toHaveLength(1);
      const [sheet] = linking;
      const base = sheet.split(sep).at(-1);
      const users = code.filter((path) => resolve(path, '..') === resolve(sheet, '..')
        && readFileSync(path, 'utf8').includes(`'./${base}?url'`));
      expect(users, `${base} is linked by one module beside it`).toHaveLength(1);
      expect(readFileSync(users[0], 'utf8')).toContain('lazySheet(');
    }
  });

  it('is not restyled from a later start-up part, where a tie would go the other way', () => {
    /* The readers see an on-demand part where it is named; a screen has it
     * after the whole start-up sheet. So a later start-up rule that names one
     * of its classes used to win a tie on order and now loses it. Each entry
     * below was checked: the later rule has the higher specificity (or sets
     * nothing the part's rule sets), so order never decided it. A new one
     * belongs in the part's own file; failing that, check it the same way and
     * add it here. */
    const CHECKED = {
      'detail/states.css': ['hd-entity__figure', 'hd-entity__rangebtn'],
      // The music face's filters, rooms and artwork (the action bar's own art
      // sits outside the results): other elements, or nothing the face's rule sets.
      'pages/media-grammar.css': ['hd-musicface__extras', 'hd-musicface__filters', 'hd-musicface__rooms', 'hd-result__art'],
      'pages/window.css': ['hd-mc__title', 'hd-recipeshost'],
      'pages/phone.css': [
        'hd-mc__list', 'hd-musicface__results', 'hd-musicface__side',
        'hd-recipe', 'hd-recipes', 'hd-recipes__browse', 'hd-recipes__grid', 'hd-recipeshost',
        'hd-results', 'hd-results__list', 'hd-results__list--wall',
      ],
      'themes/board.css': ['hd-entity__rangebtn'],
      'rtl.css': ['hd-mc__back', 'hd-mm__progress', 'hd-mm__transport'],
    };
    const classesIn = (file) => new Set([...uncommented(file).matchAll(/\.(hd-[\w-]+)/g)].map((m) => m[1]));
    const later = new Set(onDemand);
    const seen = new Set();
    const owned = new Set();
    const found = {};
    for (const file of parts) {
      const classes = classesIn(file);
      if (later.has(file)) {
        // Its own: a class no start-up part before it names.
        for (const c of classes) if (!seen.has(c)) owned.add(c);
        continue;
      }
      const hits = [...classes].filter((c) => owned.has(c)).sort();
      if (hits.length) found[name(file)] = hits;
      for (const c of classes) seen.add(c);
    }
    // Hundreds of classes are the parts' own; none found would mean nothing was examined.
    expect(owned.size).toBeGreaterThan(150);
    expect(found).toEqual(CHECKED);
  });
});

describe('no reader opens the sheet by path', () => {
  // The helper is the one place that may name the entry or a part in a string.
  // This file is the other: it spells each form of a read out below to prove
  // the census would see it, so it is exempt from its own census.
  const ALLOWED = new Set([resolve(FRONTEND, 'tools', 'runtime-css.mjs'), import.meta.filename]);
  // Skipped by name, so only names that mean the same thing at any depth. The
  // parts directory is not skipped: its .css files fall to the extension
  // filter below, and a directory that happens to be called css elsewhere
  // still gets read.
  const SKIP = new Set(['node_modules', 'coverage', 'dist', '.hallmark']);
  const sources = filesUnder(FRONTEND, SKIP).filter((path) => /\.(m?js|tsx?)$/.test(path));

  // A quoted path is a read. A mention in a comment is prose and is fine, and
  // the comments put file names in backticks, so only the string quotes count.
  // Two spellings: the path in one string ('../runtime/runtime.css',
  // 'runtime/css/chrome/dock.css'), with no whitespace inside the quotes so
  // that prose between two apostrophes does not match, and the join() form
  // that hands the segments over one at a time ('runtime', 'css', …).
  const OPENS = [
    /['"][^'"\s]*(?:runtime\.css|runtime\/css\/)[^'"\s]*['"]/,
    /['"]runtime['"]\s*,\s*['"](?:css|runtime\.css)['"]/,
  ];
  const opensByPath = (text) => OPENS.some((form) => form.test(text));

  it('examines the source tree, not an empty list', () => {
    expect(sources.length).toBeGreaterThan(200);
    expect(sources).toContain(RUNTIME_CSS_PATH.replace(/runtime[/\\]runtime\.css$/, 'src/runtime/design-rules.test.js'));
  });

  it('would catch each spelling of a read, and not a sentence', () => {
    // The forms the readers used before the split, plus a part by either
    // spelling. Each is what the census below has to be able to see.
    for (const read of [
      "readFileSync(join(here, '..', 'runtime', 'runtime.css'))",
      "readFileSync('runtime/runtime.css')",
      "new URL('../runtime/runtime.css', import.meta.url)",
      "readFileSync('runtime/css/chrome/dock.css')",
      "readFileSync(join(here, '..', 'runtime', 'css', 'chrome', 'dock.css'))",
      'readFileSync("runtime/css/tokens/root.css")',
    ]) expect(opensByPath(read), read).toBe(true);
    expect(opensByPath("// the sheet's rules live in runtime.css, and the browser's loader")).toBe(false);
  });

  it('finds every quoted path to the entry or a part', () => {
    const opens = sources
      .filter((path) => !ALLOWED.has(path))
      .filter((path) => opensByPath(readFileSync(path, 'utf8')))
      .map((path) => path.slice(FRONTEND.length + 1));
    expect(opens, 'read the sheet through tools/runtime-css.mjs, which inlines its imports').toEqual([]);
  });
});
