/**
 * The languages manifest is current (tools/i18n-languages.js): every
 * i18n/<locale>/ folder is listed, with its direction and coverage as the
 * catalogs hold them now.
 */
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { build, MANIFEST, serialize } from './i18n-languages.js';
import { directionOf, LANGUAGES } from '../src/core/i18n.js';

describe('the languages manifest', () => {
  it('matches the catalogs (run `node tools/i18n-languages.js --write` in frontend/)', () => {
    expect(readFileSync(MANIFEST, 'utf8')).toBe(serialize(build()));
  });

  it('gives each language the direction core/i18n.js lays it out in', () => {
    for (const language of LANGUAGES) expect(language.dir).toBe(directionOf(language.tag));
  });

  it('lists US English first, whole', () => {
    expect(LANGUAGES[0]).toMatchObject({ tag: 'en-US', dir: 'ltr', screens: 1, admin: 1 });
  });
});
