/**
 * The minute boundary.
 *
 * Three idle clocks and the strip each kept a cadence of their own — 20s, 10s,
 * 10s, and a boundary timer — so the wall's minute arrived at four different
 * moments, one of them up to twenty seconds late. One helper, one moment.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { everyMinute, msToNextMinute } from './minute.js';

beforeEach(() => {
  vi.useFakeTimers({ now: new Date(2026, 6, 30, 14, 5, 37) });
});

afterEach(() => {
  vi.useRealTimers();
});

describe('msToNextMinute', () => {
  it('is what is left of the current minute', () => {
    expect(msToNextMinute(Date.now())).toBe(23_000);
  });

  it('is a whole minute exactly on the boundary', () => {
    expect(msToNextMinute(new Date(2026, 6, 30, 14, 6, 0).getTime())).toBe(60_000);
  });
});

describe('everyMinute', () => {
  it('fires on the boundary, then on every boundary after it', () => {
    const fn = vi.fn();
    const stop = everyMinute(fn);
    vi.advanceTimersByTime(22_900);
    expect(fn).not.toHaveBeenCalled();
    vi.advanceTimersByTime(200);
    expect(fn).toHaveBeenCalledTimes(1);
    // 100ms past the boundary now; the next one is 59.9s away.
    vi.advanceTimersByTime(59_800);
    expect(fn).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(200);
    expect(fn).toHaveBeenCalledTimes(2);
    stop();
  });

  it('holds one timer between boundaries — no per-second churn', () => {
    const stop = everyMinute(() => {});
    expect(vi.getTimerCount()).toBe(1);
    vi.advanceTimersByTime(60_000);
    expect(vi.getTimerCount()).toBe(1);
    stop();
  });

  it('stops, and stays stopped', () => {
    const fn = vi.fn();
    const stop = everyMinute(fn);
    stop();
    vi.advanceTimersByTime(180_000);
    expect(fn).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });

  it('a callback that throws does not stop the clock', () => {
    const fn = vi.fn(() => {
      throw new Error('paint failed');
    });
    const stop = everyMinute(fn);
    expect(() => vi.advanceTimersByTime(23_000)).toThrow('paint failed');
    expect(vi.getTimerCount()).toBe(1);
    stop();
  });
});
