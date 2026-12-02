import { describe, expect, it } from 'vitest';
import { legacyCss, legacyName, literal } from '../../scripts/legacy-css.mjs';

describe('the stylesheet for a browser without color-mix() (scripts/legacy-css.mjs)', () => {
  it('mixes two literal colors exactly', () => {
    expect(legacyCss('a{color:color-mix(in srgb,#ff0000 50%,#0000ff)}')).toBe('a{color:rgba(128,0,128,1)}');
    expect(legacyCss('a{color:color-mix(in srgb, white, black)}')).toBe('a{color:rgba(128,128,128,1)}');
  });

  it('turns a literal over transparent into that color at the strength', () => {
    expect(legacyCss('a{background:color-mix(in srgb,#06050c 30%,transparent)}'))
      .toBe('a{background:rgba(6,5,12,0.3)}');
  });

  it('keeps the stronger side of a mix over a custom property', () => {
    expect(legacyCss('a{color:color-mix(in srgb,var(--hd-alert) 80%,var(--hd-text))}')).toBe('a{color:var(--hd-alert)}');
    expect(legacyCss('a{color:color-mix(in srgb,var(--hd-bg) 30%,#06050c)}')).toBe('a{color:#06050c}');
    expect(legacyCss('a{--x:color-mix(in oklab,var(--a) 60%,transparent)}')).toBe('a{--x:var(--a)}');
  });

  it('draws a faint custom-property tint over nothing as a neutral gray at twice the strength', () => {
    // A chip's ground and a slider's track: invisible on an old iPad before.
    expect(legacyCss('a{background:color-mix(in srgb,var(--hd-text) 10%,transparent)}'))
      .toBe('a{background:rgba(128,128,128,0.2)}');
    expect(legacyCss('a{background:color-mix(in srgb,transparent,var(--hd-text) 12%)}'))
      .toBe('a{background:rgba(128,128,128,0.24)}');
  });

  it('reads a fallback inside var() and a percentage written first', () => {
    expect(legacyCss('a{color:color-mix(in srgb,70% var(--a, rgb(1, 2, 3)),var(--b))}')).toBe('a{color:var(--a, rgb(1, 2, 3))}');
  });

  it('replaces every color-mix() and leaves everything else alone', () => {
    const css = 'a{border:1px solid color-mix(in srgb,var(--a) 50%,transparent);box-shadow:0 0 2px color-mix(in srgb,#000 20%,transparent)}b{color:red}';
    const out = legacyCss(css);
    expect(out).not.toContain('color-mix(');
    expect(out).toBe('a{border:1px solid var(--a);box-shadow:0 0 2px rgba(0,0,0,0.2)}b{color:red}');
  });

  it('reads the colors it can compute', () => {
    expect(literal('#abc')).toEqual([170, 187, 204, 1]);
    expect(literal('#00000080')[3]).toBeCloseTo(0.502, 2);
    expect(literal('rgba(17, 22, 28, .12)')).toEqual([17, 22, 28, 0.12]);
    expect(literal('var(--x)')).toBeNull();
  });

  it('names the copy beside the modern sheet, the way wall-boot.js finds it', () => {
    expect(legacyName('assets/runtime-BgZ_d0D.css')).toBe('assets/runtime-BgZ_d0D.legacy.css');
  });
});
