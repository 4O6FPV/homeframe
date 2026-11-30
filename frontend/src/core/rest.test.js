/**
 * The shared rest flag and the interval that honours it — core/rest.js.
 *
 * The contract under test is the one every periodic loader now leans on: no
 * tick lands while the panel rests, exactly one skipped tick is repaid on
 * wake, and a rest shorter than the loader's own cadence earns no refresh at
 * all — the data is no staler than it would have been awake.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { isResting, onWake, restFace, restingInterval, setRestFace, setResting } from './rest.js';

beforeEach(() => {
  vi.useFakeTimers();
  setResting(false);
});

afterEach(() => {
  // The flag is module state on purpose (one panel, one answer); a test that
  // leaves it set would put every later widget test to sleep.
  setResting(false);
  vi.useRealTimers();
});

describe('the rest flag', () => {
  it('starts awake', () => {
    expect(isResting()).toBe(false);
  });

  it('notifies wake listeners on the resting→awake edge, and only then', () => {
    const woke = vi.fn();
    const off = onWake(woke);

    setResting(true);
    expect(woke).not.toHaveBeenCalled();
    // A repeated assertion of the same state is an acknowledgement, not an edge.
    setResting(false);
    setResting(false);
    expect(woke).toHaveBeenCalledTimes(1);
    off();
    setResting(true);
    setResting(false);
    expect(woke).toHaveBeenCalledTimes(1);
  });

  it('one listener throwing does not stop the others waking', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const woke = vi.fn();
    onWake(() => {
      throw new Error('boom');
    });
    const off = onWake(woke);
    setResting(true);
    setResting(false);
    expect(woke).toHaveBeenCalledTimes(1);
    off();
  });
});

describe('restingInterval', () => {
  it('ticks normally while the panel is awake', () => {
    const load = vi.fn();
    const stop = restingInterval(load, 1000);
    vi.advanceTimersByTime(3000);
    expect(load).toHaveBeenCalledTimes(3);
    stop();
  });

  it('skips ticks while resting and repays exactly one on wake', () => {
    const load = vi.fn();
    const stop = restingInterval(load, 1000);

    setResting(true);
    // Hours of rest, none of it fetched: the whole point.
    vi.advanceTimersByTime(10_000);
    expect(load).not.toHaveBeenCalled();

    setResting(false);
    // One refresh, immediately — not a burst of ten catch-up ticks.
    expect(load).toHaveBeenCalledTimes(1);
    stop();
  });

  it('a rest shorter than the cadence earns no wake refresh', () => {
    const load = vi.fn();
    const stop = restingInterval(load, 1000);
    setResting(true);
    vi.advanceTimersByTime(500); // no tick fell inside the rest
    setResting(false);
    expect(load).not.toHaveBeenCalled();
    stop();
  });

  it('stop() clears both the interval and the wake subscription', () => {
    const load = vi.fn();
    const stop = restingInterval(load, 1000);
    setResting(true);
    vi.advanceTimersByTime(2000); // a tick was missed…
    stop();
    setResting(false); // …but a stopped loader owes nothing
    vi.advanceTimersByTime(5000);
    expect(load).not.toHaveBeenCalled();
  });
});

describe('the resting face claim', () => {
  it('survives the old window being destroyed after the new one claimed', () => {
    const oldWindow = setRestFace('window');
    const newWindow = setRestFace('window');
    oldWindow();
    expect(restFace()).toBe('window');
    newWindow();
    expect(restFace()).toBeNull();
  });
});
