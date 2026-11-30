import { beforeEach, describe, expect, it, vi } from 'vitest';

import { doneSteps, getCook, nextStep, onCook, resetCook, setCook, timerLeft } from './cook.js';

beforeEach(() => resetCook());

describe('the cook state', () => {
  it('takes a body and tells the listeners', () => {
    const heard = vi.fn();
    onCook(heard);
    expect(setCook({ now: 100, progress: { chili: { done: [0, 2] } }, timers: [] })).toBe(true);
    expect(heard).toHaveBeenCalledTimes(1);
    expect([...doneSteps('chili')]).toEqual([0, 2]);
  });

  it('drops an answer older than the one it holds', () => {
    setCook({ now: 200, progress: { chili: { done: [1] } }, timers: [] });
    expect(setCook({ now: 150, progress: {}, timers: [] })).toBe(false);
    expect([...doneSteps('chili')]).toEqual([1]);
  });

  it('ignores nonsense', () => {
    expect(setCook(null)).toBe(false);
    expect(getCook().timers).toEqual([]);
  });

  it('counts a timer down on the server clock, whatever this one says', () => {
    // The server says it is 1000; this screen thinks it is 940 (a minute slow).
    setCook({ now: 1000, timers: [], progress: {} }, 940_000);
    const timer = { state: 'running', ends_at: 1300 };
    expect(timerLeft(timer, 940_000)).toBeCloseTo(300);
    expect(timerLeft(timer, 1_000_000)).toBeCloseTo(240);
    expect(timerLeft({ state: 'paused', remaining: 42 })).toBe(42);
    expect(timerLeft({ state: 'done' })).toBe(0);
    expect(timerLeft({ state: 'running', ends_at: 900 }, 940_000)).toBe(0);
  });

  it('finds the step you are on', () => {
    expect(nextStep(new Set(), 3)).toBe(0);
    expect(nextStep(new Set([0, 1]), 3)).toBe(2);
    expect(nextStep(new Set([0, 2]), 3)).toBe(1);
    expect(nextStep(new Set([0, 1, 2]), 3)).toBe(-1);
  });
});
