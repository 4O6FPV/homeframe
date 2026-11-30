/**
 * Rate limiting — FR-W-2's hard numeric criterion.
 *
 * "drag-to-dim sets brightness with debounce (no service spam — ≤1 call/150ms)"
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { rateLimited } from './rate.js';

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe('rateLimited', () => {
  it('fires the first call immediately so the UI feels responsive', () => {
    const spy = vi.fn();
    rateLimited(spy, 150)(10);
    expect(spy).toHaveBeenCalledWith(10);
  });

  it('holds subsequent calls to at most one per interval', () => {
    const spy = vi.fn();
    const limited = rateLimited(spy, 150);

    // Simulate a drag firing every frame for one second.
    for (let elapsed = 0; elapsed < 1000; elapsed += 16) {
      limited(elapsed);
      vi.advanceTimersByTime(16);
    }
    limited.flush();

    // 1000ms at <=1 per 150ms allows ~7, plus the leading call.
    expect(spy.mock.calls.length).toBeLessThanOrEqual(8);
    expect(spy.mock.calls.length).toBeGreaterThan(1);
  });

  it('never exceeds one call per interval between any two calls', () => {
    const times = [];
    const limited = rateLimited(() => times.push(Date.now()), 150);

    for (let frame = 0; frame < 60; frame += 1) {
      limited(frame);
      vi.advanceTimersByTime(16);
    }

    for (let index = 1; index < times.length; index += 1) {
      expect(times[index] - times[index - 1]).toBeGreaterThanOrEqual(150);
    }
  });

  it('always delivers the final value, not a stale one', () => {
    const spy = vi.fn();
    const limited = rateLimited(spy, 150);

    limited(1);
    limited(2);
    limited(3);
    limited(99); // the value the finger actually landed on
    vi.advanceTimersByTime(200);

    expect(spy).toHaveBeenLastCalledWith(99);
  });

  it('flush sends the pending value immediately on release', () => {
    const spy = vi.fn();
    const limited = rateLimited(spy, 150);

    limited(1);
    spy.mockClear();
    limited(42);
    limited.flush();

    expect(spy).toHaveBeenCalledWith(42);
  });

  it('flush is a no-op when nothing is pending', () => {
    const spy = vi.fn();
    const limited = rateLimited(spy, 150);
    limited(1);
    vi.advanceTimersByTime(200);
    spy.mockClear();

    limited.flush();
    expect(spy).not.toHaveBeenCalled();
  });

  it('cancel discards the pending value', () => {
    const spy = vi.fn();
    const limited = rateLimited(spy, 150);
    limited(1);
    spy.mockClear();
    limited(2);
    limited.cancel();
    vi.advanceTimersByTime(500);

    expect(spy).not.toHaveBeenCalled();
  });
});
