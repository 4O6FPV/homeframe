/**
 * The gauge's arc geometry — FR-W-13.
 *
 * Worth testing at this level because the widget *is* the geometry: a rendered
 * check can only show that a `<path>` exists, and this path existed and was
 * wrong in two independent ways for as long as the widget had been shipping.
 * Neither was visible, because the stroke was missing too.
 */

import { describe, expect, it } from 'vitest';

import { _arcPath as arcPath } from './tier2.js';

/** The `x,y` an arc command ends on. */
function endpoint(d) {
  const match = d.match(/([\d.-]+),([\d.-]+)$/);
  return match ? { x: Number(match[1]), y: Number(match[2]) } : null;
}

const flags = (d) => d.match(/A40,40 0 (\d),(\d)/)?.slice(1, 3);

describe('arcPath', () => {
  it('draws nothing at zero', () => {
    // A bare moveto: a visible dot at the left endpoint would claim a reading
    // the entity does not have.
    expect(arcPath(0)).toBe('M10,55');
    expect(arcPath(-1)).toBe('M10,55');
  });

  it('starts at the left endpoint and ends at the right one', () => {
    expect(arcPath(0.25).startsWith('M10,55 ')).toBe(true);
    const full = endpoint(arcPath(1));
    expect(full.x).toBeCloseTo(90, 1);
    expect(full.y).toBeCloseTo(55, 1);
  });

  it('is a real arc at full, not a degenerate one', () => {
    // The track is drawn at exactly this fraction. When the endpoint coincided
    // with the start, SVG treated the command as a no-op and the track was
    // invisible on every gauge — including a gauge reading 100%.
    const end = endpoint(arcPath(1));
    expect(Math.hypot(end.x - 10, end.y - 55)).toBeGreaterThan(1);
  });

  it('passes over the top at half', () => {
    const end = endpoint(arcPath(0.5));
    expect(end.x).toBeCloseTo(50, 1);
    expect(end.y).toBeCloseTo(15, 1);
  });

  it('grows from the left, not the right', () => {
    // The original measured its angle from the far end and negated the cosine,
    // which mirrored the dial: a quarter-full gauge drew its fill on the right.
    const quarter = endpoint(arcPath(0.25));
    const threeQuarters = endpoint(arcPath(0.75));
    expect(quarter.x).toBeLessThan(50);
    expect(threeQuarters.x).toBeGreaterThan(50);
    expect(quarter.x).toBeLessThan(threeQuarters.x);
  });

  it('never asks for the long way round the circle', () => {
    // A half-dial sweeps at most 180 degrees, so the minor arc is always the
    // one wanted. `large-arc-flag: 1` above half sent a 68% gauge the other way
    // and drew a near-complete ring that hung out of its own tile.
    for (const fraction of [0.1, 0.49, 0.5, 0.51, 0.68, 0.9, 1]) {
      expect(flags(arcPath(fraction)), `fraction ${fraction}`).toEqual(['0', '1']);
    }
  });

  it('stays inside the 100x60 viewBox at every fraction', () => {
    for (let step = 0; step <= 20; step += 1) {
      const end = endpoint(arcPath(step / 20 || 0.001));
      expect(end.x, `x at ${step / 20}`).toBeGreaterThanOrEqual(10);
      expect(end.x, `x at ${step / 20}`).toBeLessThanOrEqual(90);
      expect(end.y, `y at ${step / 20}`).toBeGreaterThanOrEqual(15);
      expect(end.y, `y at ${step / 20}`).toBeLessThanOrEqual(55);
    }
  });

  it('clamps rather than extrapolating past full', () => {
    expect(arcPath(1.5)).toBe(arcPath(1));
  });

  it('moves monotonically along the dial', () => {
    let previous = -Infinity;
    for (let step = 1; step <= 20; step += 1) {
      const { x } = endpoint(arcPath(step / 20));
      expect(x).toBeGreaterThan(previous);
      previous = x;
    }
  });
});
