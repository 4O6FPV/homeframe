import { describe, expect, it } from 'vitest';

import { HEIGHT_CLIFFS_EM, RUNG_BOUNDS_EM, SQUAT_RATIO, WIDE_EM, rungOf } from './rung.js';

/** A box of `h` × `w` em at a 16px tile font. */
const em = (h, w = 30) => ({ contentHeightPx: h * 16, contentWidthPx: w * 16, fontPx: 16 });

describe('rungOf', () => {
  it('names the four height rungs on both sides of every cliff', () => {
    expect(rungOf(em(8.999)).rung).toBe('strip');
    expect(rungOf(em(9)).rung).toBe('card');
    expect(rungOf(em(15.999)).rung).toBe('card');
    expect(rungOf(em(16)).rung).toBe('tall');
    expect(rungOf(em(23.999)).rung).toBe('tall');
    expect(rungOf(em(24)).rung).toBe('hero');
    expect(rungOf(em(40)).rung).toBe('hero');
  });

  it('publishes the cliffs it partitions on', () => {
    expect(RUNG_BOUNDS_EM).toEqual({ card: 9, tall: 16, hero: 24 });
    expect([...HEIGHT_CLIFFS_EM]).toEqual([9, 16, 24]);
    expect(WIDE_EM).toBe(20);
    expect(SQUAT_RATIO).toBe(2);
  });

  it('cuts narrow from wide at 20em of content width', () => {
    expect(rungOf(em(12, 19.999)).width).toBe('narrow');
    expect(rungOf(em(12, 20)).width).toBe('wide');
  });

  it('cuts square from squat at a width:height ratio of 2', () => {
    expect(rungOf(em(10, 19.99)).shape).toBe('square');
    expect(rungOf(em(10, 20)).shape).toBe('squat');
  });

  it('measures the height margin to the nearest cliff, and only the height', () => {
    // The plan's two measured points: the desk's 2-row card at 10.3em and the
    // tablet's TV strip at 8.5em.
    expect(rungOf(em(8.5)).marginEm).toBe(0.5);
    expect(rungOf(em(10.3)).marginEm).toBe(1.3);
    expect(rungOf(em(9.75)).marginEm).toBe(0.75);
    // 17em is 1 from the 16em cliff and 7 from the 24em one.
    expect(rungOf(em(17)).marginEm).toBe(1);
  });

  it('reports the width margin separately, for the batches that re-cut width', () => {
    expect(rungOf(em(12, 20.25)).widthMarginEm).toBe(0.25);
    expect(rungOf(em(12, 19.5)).widthMarginEm).toBe(0.5);
  });

  it('is scale-independent: the same em box at twice the font is the same rung', () => {
    const small = rungOf({ contentHeightPx: 160, contentWidthPx: 320, fontPx: 16 });
    const large = rungOf({ contentHeightPx: 320, contentWidthPx: 640, fontPx: 32 });
    expect(large).toEqual(small);
    expect(small.hEm).toBe(10);
  });

  it('answers null for a box it cannot measure, because that is not a rung', () => {
    expect(rungOf({ contentHeightPx: NaN, contentWidthPx: 100, fontPx: 16 })).toBeNull();
    expect(rungOf({ contentHeightPx: 100, contentWidthPx: 100 })).toBeNull();
    expect(rungOf({ contentHeightPx: 100, contentWidthPx: 100, fontPx: 0 })).toBeNull();
    expect(rungOf({ contentHeightPx: 100, contentWidthPx: 100, fontPx: -16 })).toBeNull();
    expect(rungOf({ contentHeightPx: -1, contentWidthPx: 100, fontPx: 16 })).toBeNull();
    expect(rungOf({ contentHeightPx: 100, contentWidthPx: -1, fontPx: 16 })).toBeNull();
    expect(rungOf({ contentHeightPx: 100, contentWidthPx: 100, fontPx: Infinity })).toBeNull();
    expect(rungOf()).toBeNull();
  });

  it('reads a zero-height box as a strip rather than a squat divide by zero', () => {
    const r = rungOf({ contentHeightPx: 0, contentWidthPx: 320, fontPx: 16 });
    expect(r.rung).toBe('strip');
    expect(r.shape).toBe('square');
  });
});
