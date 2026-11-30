/**
 * The tile sparkline — the design language's brief is exact (area fill, faint
 * grid, emphasized endpoint), so each of the three is asserted by name.
 */

import { describe, expect, it } from 'vitest';

import { buildSparkline, sparkGeometry, sparklineRefreshMs, SPARK_VIEW } from './sparkline.js';

const HOUR = 3600_000;
const T0 = 1_721_000_000_000;
const series = (...values) =>
  values.map((value, index) => ({ at: T0 + index * HOUR, value }));

describe('geometry', () => {
  it('is null with fewer than two points — nothing honest to draw', () => {
    expect(sparkGeometry([])).toBeNull();
    expect(sparkGeometry(series(21))).toBeNull();
    expect(sparkGeometry(undefined)).toBeNull();
  });

  it('draws a line that starts with a move and an area that closes', () => {
    const geometry = sparkGeometry(series(20, 21, 22));
    expect(geometry.line.startsWith('M')).toBe(true);
    expect(geometry.area.endsWith('Z')).toBe(true);
  });

  it('rises as the value rises (SVG y grows downward)', () => {
    const geometry = sparkGeometry(series(10, 20));
    const ys = [...geometry.line.matchAll(/[ML][\d.]+,([\d.]+)/g)].map((m) => Number(m[1]));
    expect(ys[1]).toBeLessThan(ys[0]);
  });

  it('puts the endpoint on the last sample', () => {
    const geometry = sparkGeometry(series(10, 20, 15));
    const last = [...geometry.line.matchAll(/[ML]([\d.]+),([\d.]+)/g)].at(-1);
    expect(geometry.end.x).toBeCloseTo(Number(last[1]), 0);
    expect(geometry.end.y).toBeCloseTo(Number(last[2]), 0);
  });

  it('keeps the grid inside the plot, not on the frame', () => {
    const geometry = sparkGeometry(series(20, 21));
    expect(geometry.grid).toHaveLength(2);
    for (const y of geometry.grid) {
      expect(y).toBeGreaterThan(0);
      expect(y).toBeLessThan(SPARK_VIEW.height);
    }
  });

  it('survives a sensor that has not moved all day', () => {
    // A flat series must not divide by zero into NaN paths.
    const geometry = sparkGeometry(series(21, 21, 21));
    expect(geometry.line).not.toContain('NaN');
  });
});

describe('the drawn element', () => {
  it('carries area, line, faint grid and the emphasized endpoint', () => {
    const svg = buildSparkline(series(19, 22, 20));
    expect(svg.querySelector('.hd-spark__area')).not.toBeNull();
    expect(svg.querySelector('.hd-spark__line')).not.toBeNull();
    expect(svg.querySelectorAll('.hd-spark__grid').length).toBe(2);
    expect(svg.querySelector('.hd-spark__dot')).not.toBeNull();
  });

  it('is decorative to a screen reader — the value line carries the number', () => {
    expect(buildSparkline(series(1, 2)).getAttribute('aria-hidden')).toBe('true');
  });

  it('returns null rather than an empty frame', () => {
    expect(buildSparkline([])).toBeNull();
  });
});

describe('refresh cadence per tier', () => {
  it('refreshes lazily on the low rung', () => {
    // NFR-1: a 1GB board has better uses for its cycles than re-plotting a
    // line whose newest point is minutes old.
    expect(sparklineRefreshMs('low')).toBe(5 * 60 * 1000);
  });

  it('is still a background cadence, not a poll, elsewhere', () => {
    expect(sparklineRefreshMs('standard')).toBe(2 * 60 * 1000);
    expect(sparklineRefreshMs('high')).toBe(2 * 60 * 1000);
  });
});
