/**
 * One type system per theme (#53): within a theme, every surface draws in that
 * theme's display face and its text face, and nothing else.
 *
 * A viewer of the promo saw the fonts change between views. Part of that was
 * the cut between themes, and part was real: the stack for code and figures
 * (`--hd-mono`) was Geist Mono on every theme whose text is Geist (Bloom,
 * Cinema, Night Hotel name no mono face), and the system's monospace on every
 * other, so the markdown in a note or a message wore a third face.
 *
 * Held here in three parts, all read off disk, so a new surface is covered
 * the day it is written:
 *
 *  1. Every shipped theme, compiled as the server compiles it
 *     (harness/themes.json, kept in step by backend tests/unit/test_themes.py):
 *     each face variable it sets leads with one of its two faces, and the faces
 *     it loads are those two.
 *  2. Every rule in the screens' stylesheet (boards, the calendar, detail
 *     sheets, the attention and message cards, the phone, the TV, the night
 *     and resting faces, and the admin's previews, which are these same pages
 *     in a frame) names its face only through those variables, or inherits.
 *  3. No script sets a face of its own (an inline style, a canvas font).
 */

import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

import { readRuntimeCss, runtimeCssSegments } from '../../tools/runtime-css.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const src = join(here, '..');
const THEMES = JSON.parse(readFileSync(join(src, 'harness', 'themes.json'), 'utf8'));

/** The bundled faces (backend themes/schema.py FONTS), by id, as CSS names them. */
const FACES = {
  'plus-jakarta-sans': 'Plus Jakarta Sans',
  geist: 'Geist',
  'geist-mono': 'Geist Mono',
  newsreader: 'Newsreader',
  'atkinson-hyperlegible-next': 'Atkinson Hyperlegible Next',
  fredoka: 'Fredoka',
  'cormorant-garamond': 'Cormorant Garamond',
};
/**
 * The one face a theme's stacks may name besides its own two: Arabic letters,
 * which none of the theme faces has, fall to Noto Sans Arabic (runtime
 * css/tokens/fonts.css, fetched by unicode-range only when Arabic is on the
 * glass). It draws only what the theme's faces cannot, so a Latin surface
 * never wears it; it stands after the theme's face, never first. No other
 * face is allowed here: a new script fallback is named in this list, with its
 * reason.
 */
const SCRIPT_FALLBACKS = ['Noto Sans Arabic'];
/** The variables a face is named through; a theme sets each. */
const FACE_VARS = ['--hd-font-family', '--hd-font-display', '--hd-mono'];

/** The first family of a stack, unquoted: the face that draws once the bundled faces load. */
const lead = (stack) => stack.split(',')[0].trim().replace(/^['"]|['"]$/g, '');
/** Every bundled face a stack names, anywhere in it. */
const bundled = (stack) => [...Object.values(FACES), ...SCRIPT_FALLBACKS]
  .filter((face) => new RegExp(`['"]${face}['"]`).test(stack));

/** A theme's two faces, by name: its display face and its text face. */
function facesOf(theme) {
  const css = [theme.base['--hd-font-display'], theme.base['--hd-font-family']].map(lead);
  return new Set(css);
}

describe('one type system per theme (#53)', () => {
  const ids = Object.keys(THEMES);

  it('covers every shipped theme', () => {
    expect(ids.length).toBe(11);
    for (const id of ids) {
      for (const name of FACE_VARS) expect(THEMES[id].base[name], `${id} ${name}`).toBeTruthy();
      // Its two faces are bundled ones, so what draws is what the theme named.
      for (const face of facesOf(THEMES[id])) expect(Object.values(FACES), `${id}: ${face}`).toContain(face);
    }
  });

  it('every face variable of a theme leads with one of its two faces, and names no other bundled face', () => {
    const wrong = [];
    for (const id of ids) {
      const theme = THEMES[id];
      const two = facesOf(theme);
      for (const [name, value] of Object.entries(theme.base)) {
        if (!/font|mono/.test(name) || typeof value !== 'string' || !value.includes(',')) continue;
        if (!two.has(lead(value))) wrong.push(`${id} ${name} draws ${lead(value)}`);
        for (const face of bundled(value)) {
          if (!two.has(face) && !SCRIPT_FALLBACKS.includes(face)) wrong.push(`${id} ${name} names ${face}`);
        }
        // The script fallback is in every face stack, and after the theme's face.
        for (const face of SCRIPT_FALLBACKS) {
          const at = value.indexOf(`'${face}'`);
          if (at < 0) wrong.push(`${id} ${name} has no ${face} fallback`);
          else if (at < value.indexOf(',')) wrong.push(`${id} ${name} leads with ${face}`);
        }
      }
    }
    expect(wrong, 'a face outside the theme’s display and text faces').toEqual([]);
  });

  it('loads only its two faces', () => {
    for (const id of ids) {
      const two = facesOf(THEMES[id]);
      const loads = THEMES[id].fonts.map((f) => FACES[f]);
      expect(new Set(loads), id).toEqual(two);
    }
  });

  it('the stylesheet names a face only through the theme’s variables', () => {
    // @font-face declares the bundled faces; it draws nothing.
    const css = readRuntimeCss()
      .replace(/\/\*[\s\S]*?\*\//g, '')
      .replace(/@font-face\s*\{[^}]*\}/g, '');
    const ok = /^(?:inherit|var\(--hd-(?:font-family|font-display|mono)\))(?:\s*!important)?$/;
    const wrong = [];
    // `font-family:` and the `font:` shorthand; a custom property's own
    // definition (`--hd-font-family:`) is a variable, held by part 1.
    for (const m of css.matchAll(/(?:^|[;{\s])font-family\s*:\s*([^;}]+)/g)) {
      if (!ok.test(m[1].trim())) wrong.push(`font-family: ${m[1].trim()}`);
    }
    for (const m of css.matchAll(/(?:^|[;{\s])font\s*:\s*([^;}]+)/g)) {
      const value = m[1].trim().replace(/\s*!important$/, '');
      if (value === 'inherit') continue;
      if (!/var\(--hd-(?:font-family|font-display|mono)\)$/.test(value)) wrong.push(`font: ${value}`);
    }
    expect(wrong, 'a face named outside the theme').toEqual([]);
  });

  it('the stylesheet’s own look, before a theme arrives, is one face too', () => {
    // Each token file as the sheet inlines it (tools/runtime-css.mjs).
    const segments = runtimeCssSegments();
    const tokens = (file) => segments
      .filter((seg) => seg.file.endsWith(`tokens/${file}`))
      .map((seg) => seg.text)
      .join('\n')
      .replace(/\/\*[\s\S]*?\*\//g, '');
    const first = (text, name) => text.match(new RegExp(`${name}:\\s*([^;]+);`))?.[1].trim();
    for (const file of ['root.css', 'bloom.css']) {
      const text = tokens(file);
      // The code stack is the text face (the theme's own, once it arrives).
      expect(first(text, '--hd-mono'), `${file} --hd-mono`).toBe('var(--hd-font-family)');
    }
    const root = tokens('root.css');
    expect(lead(first(root, '--hd-font-family'))).toBe('Plus Jakarta Sans');
    expect(first(root, '--hd-font-display')).toBe('var(--hd-font-family)');
  });

  it('no script sets a face of its own', () => {
    const files = [];
    const walk = (dir) => {
      for (const name of readdirSync(dir)) {
        const path = join(dir, name);
        if (statSync(path).isDirectory()) walk(path);
        else if (/\.js$/.test(name) && !/\.test\.js$/.test(name)) files.push(path);
      }
    };
    walk(src);
    // text-size.js reads the system's own text size off a probe nobody sees.
    const ALLOW = new Set(['runtime/text-size.js']);
    const wrong = files
      .filter((path) => !ALLOW.has(relative(src, path)))
      .filter((path) => /font-family\s*:|fontFamily|\.font\s*=\s*['"`]/.test(readFileSync(path, 'utf8')))
      .map((path) => relative(src, path));
    expect(wrong, 'scripts that set a face').toEqual([]);
  });
});
