/**
 * Every test file runs in exactly one of the suite's two projects
 * (vitest.config.js): `vm` (a vm context per file, in a reused fork) or
 * `own-process` (a fork per file), by the OWN_PROCESS list.
 *
 * The list names files. One renamed or deleted would leave a stale line that
 * says a file has a process of its own when it runs in the vm project, with
 * nothing saying so; one that is not a test file the suite includes would run
 * nowhere. Read off disk, so the config is not loaded a second time in here.
 */
import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const ROOT = resolve(import.meta.dirname, '..');
// Without its line comments: one has an apostrophe, and the lists are read by their quotes.
const config = readFileSync(resolve(ROOT, 'vitest.config.js'), 'utf8').replace(/^\s*\/\/.*$/gm, '');

/** The quoted strings of `const NAME = [ ... ];` in the config. */
function list(name) {
  const body = config.match(new RegExp(`const ${name} = \\[([^\\]]*)\\];`));
  expect(body, `vitest.config.js declares ${name}`).not.toBeNull();
  return [...body[1].matchAll(/'([^']+)'/g)].map((m) => m[1]);
}

describe('the own-process list', () => {
  const own = list('OWN_PROCESS');

  it('names test files that exist, once each', () => {
    expect(own.length).toBeGreaterThan(0);
    expect(new Set(own).size).toBe(own.length);
    for (const file of own) {
      expect(existsSync(resolve(ROOT, file)), `${file} exists`).toBe(true);
    }
  });

  it('names only files the suite includes', () => {
    // The include globs, as far as the list needs them: a directory and a suffix.
    const included = (file) => (/^(src|runtime|tools|demo)\/.+\.test\.js$/.test(file)
      || /^admin\/.+\.test\.(js|ts|tsx)$/.test(file));
    expect(list('TEST_FILES')).toEqual([
      'src/**/*.test.js', 'runtime/**/*.test.js', 'admin/**/*.test.{js,ts,tsx}',
      'tools/**/*.test.js', 'demo/**/*.test.js',
    ]);
    for (const file of own) expect(included(file), `${file} is a test file of the suite`).toBe(true);
  });

  it('is what one project includes and the other excludes', () => {
    expect(config).toMatch(/name: 'vm', pool: 'vmForks', include: TEST_FILES, exclude: \[\.\.\.configDefaults\.exclude, \.\.\.OWN_PROCESS\]/);
    expect(config).toMatch(/name: 'own-process', pool: 'forks', include: OWN_PROCESS/);
  });

  it('this file is not on it: it runs where most of the suite does', () => {
    expect(own).not.toContain('tools/vitest-projects.test.js');
  });
});
