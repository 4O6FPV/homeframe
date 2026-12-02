/**
 * The right-to-left lint (tools/physical-css.js): no stylesheet of ours says
 * left or right where it means the start or end of a line, unless the line
 * says why (`/* rtl-physical: ... *\/`).
 */
import { describe, expect, it } from 'vitest';
import { asymmetric, physicalIn, scan } from './physical-css.js';

describe('the lint', () => {
  it('finds physical properties, values and lopsided shorthands, and nothing logical', () => {
    const css = [
      '.a { margin-left: 1px; padding-inline-start: 2px; }',
      '.b { left: 0; inset-inline-end: 0; }',
      '.c { text-align: right; float: left; }',
      '.d { padding: 1px 2px 1px 3px; margin: 0 4px; }',
      '.e { border-radius: 0 9px 9px 0; border-radius: 4px; border-top-right-radius: 2px; }',
      '/* margin-left: in a comment */',
      '.f { left: 50%; transform: translateX(-50%); } /* rtl-physical: centered */',
      '.g { border-left-color: red; inset: 0; }',
    ].join('\n');
    expect(physicalIn(css)).toEqual([
      [1, 'margin-left:'],
      [2, 'left:'],
      [3, 'text-align: right; float: left'],
      [4, 'padding: 1px 2px 1px 3px'],
      [5, 'border-top-right-radius:; border-radius: 0 9px 9px 0'],
      [8, 'border-left-color:'],
    ]);
  });

  it('reads a shorthand as the browser does', () => {
    expect(asymmetric('padding', 'calc(1px + 2px) 3px 0 3px')).toBe(false);
    expect(asymmetric('margin', '0 auto 0 0')).toBe(true);
    expect(asymmetric('border-radius', '8px 8px 0 0')).toBe(false);
    expect(asymmetric('border-radius', '8px 0')).toBe(true);
    expect(asymmetric('border-radius', '50% / 10%')).toBe(false);
  });
});

describe('our stylesheets', () => {
  it('say start and end, not left and right (or mark the line rtl-physical: with why)', () => {
    const found = Object.entries(scan()).flatMap(([file, lines]) => lines.map(([line, text]) => `${file}:${line}: ${text}`));
    expect(found, 'Use logical properties (docs/TRANSLATING.md, "Right to left")').toEqual([]);
  });
});
