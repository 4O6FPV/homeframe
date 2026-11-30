import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createActivity } from './activity.js';

describe('the user-active gate', () => {
  let clock;
  beforeEach(() => {
    vi.useFakeTimers();
    clock = 1_000_000;
    document.documentElement.className = '';
  });
  afterEach(() => vi.useRealTimers());

  const make = (quietMs = 5000) => createActivity(document, { quietMs, now: () => clock });
  const advance = (ms) => {
    clock += ms;
    vi.advanceTimersByTime(ms);
  };
  const tap = () => {
    document.dispatchEvent(new Event('pointerdown'));
    document.dispatchEvent(new Event('pointerup'));
  };

  it('is idle before anyone has touched it', () => {
    expect(make().isActive()).toBe(false);
  });

  it('is in use for quietMs after a tap', () => {
    const a = make();
    tap();
    expect(a.isActive()).toBe(true);
    advance(4999);
    expect(a.isActive()).toBe(true);
    advance(2);
    expect(a.isActive()).toBe(false);
  });

  it('a finger held down is in use however long it is held', () => {
    const a = make();
    document.dispatchEvent(new Event('pointerdown'));
    advance(60_000);
    expect(a.isActive()).toBe(true);
    document.dispatchEvent(new Event('pointerup'));
    advance(5001);
    expect(a.isActive()).toBe(false);
  });

  it('an open detail screen is in use', () => {
    const a = make();
    document.documentElement.classList.add('hd-has-detail');
    expect(a.isActive()).toBe(true);
    document.documentElement.classList.remove('hd-has-detail');
    expect(a.isActive()).toBe(false);
  });

  it('whenIdle waits for the quiet period, then runs once', () => {
    const a = make();
    tap();
    const fn = vi.fn();
    a.whenIdle('reload', fn);
    advance(3000);
    expect(fn).not.toHaveBeenCalled();
    tap(); // somebody is still using it: the wait starts over
    advance(4000);
    expect(fn).not.toHaveBeenCalled();
    advance(2000);
    expect(fn).toHaveBeenCalledTimes(1);
    advance(20_000);
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it('the same key replaces the earlier wait', () => {
    const a = make();
    tap();
    const first = vi.fn();
    const second = vi.fn();
    a.whenIdle('switch', first);
    a.whenIdle('switch', second);
    advance(7000);
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });

  it('maxWaitMs runs it anyway, and says so', () => {
    const a = make();
    const fn = vi.fn();
    document.dispatchEvent(new Event('pointerdown')); // held forever
    a.whenIdle('must', fn, { maxWaitMs: 10_000 });
    advance(9000);
    expect(fn).not.toHaveBeenCalled();
    advance(2000);
    expect(fn).toHaveBeenCalledWith({ overdue: true });
  });

  it('runs promptly when already idle', () => {
    const a = make();
    const fn = vi.fn();
    a.whenIdle('now', fn);
    advance(1);
    expect(fn).toHaveBeenCalledWith({ overdue: false });
  });

  describe('what counts as busy (the kitchen\'s stale music mode, 2026-11-26)', () => {
    const OPEN = 5 * 60_000;
    const withOpen = () => createActivity(document, { quietMs: 5000, openIdleMs: OPEN, now: () => clock });

    it('something open counts while it was touched or opened in the last few minutes', () => {
      const a = withOpen();
      document.documentElement.classList.add('hd-has-detail');
      expect(a.inTask()).toBe(true);
      advance(OPEN - 1000);
      expect(a.isActive()).toBe(true);
      tap();
      advance(OPEN - 1000);
      expect(a.inTask()).toBe(true);
      document.documentElement.classList.remove('hd-has-detail');
    });

    it('a recipe being cooked holds the panel awake far longer than a sheet left open', () => {
      const a = withOpen();
      tap();
      document.documentElement.classList.add('hd-has-detail');
      const recipe = Object.assign(document.createElement('div'), { hidden: false });
      recipe.dataset.hdAwake = '';
      document.body.append(recipe);
      expect(a.inTask()).toBe(true); // opened now
      advance(20 * 60_000);
      expect(a.inTask()).toBe(true);
      recipe.hidden = true; // back to the book: an ordinary page again
      expect(a.inTask()).toBe(false);
      recipe.hidden = false;
      advance(30 * 60_000); // 50 min untouched: nobody is cooking
      expect(a.inTask()).toBe(false);
      recipe.remove();
      document.documentElement.classList.remove('hd-has-detail');
    });

    it('left open and untouched, it is idle, and a reload waiting on it runs', () => {
      const a = withOpen();
      tap();
      document.documentElement.classList.add('hd-has-detail');
      const reload = vi.fn();
      a.whenIdle('reload', reload, { quietMs: 30_000, maxWaitMs: 15 * 60_000 });
      advance(OPEN - 2000);
      expect(reload).not.toHaveBeenCalled();
      advance(3000);
      expect(a.inTask()).toBe(false);
      expect(a.isActive()).toBe(false);
      expect(reload).toHaveBeenCalledWith({ overdue: false });
      document.documentElement.classList.remove('hd-has-detail');
    });

    it('a finger down is busy however long, and a field with text in it while typed into', () => {
      const a = withOpen();
      const field = document.createElement('input');
      document.body.append(field);
      field.focus();
      tap();
      expect(a.inTask()).toBe(false); // empty: nothing to lose
      field.value = 'abba';
      advance(10 * 60_000);
      expect(a.inTask()).toBe(true);
      advance(6 * 60_000);
      expect(a.inTask()).toBe(false); // abandoned
      field.remove();
      document.dispatchEvent(new Event('pointerdown'));
      advance(60 * 60_000);
      expect(a.inTask()).toBe(true);
      document.dispatchEvent(new Event('pointerup'));
    });

    it('the open stretch restarts when it closes and opens again', () => {
      const a = withOpen();
      document.documentElement.classList.add('hd-has-detail');
      a.inTask();
      advance(OPEN + 1000);
      expect(a.inTask()).toBe(false);
      document.documentElement.classList.remove('hd-has-detail');
      a.inTask();
      document.documentElement.classList.add('hd-has-detail');
      expect(a.inTask()).toBe(true);
      document.documentElement.classList.remove('hd-has-detail');
    });
  });

  it('cancel stops a wait', () => {
    const a = make();
    tap();
    const fn = vi.fn();
    const cancel = a.whenIdle('x', fn);
    cancel();
    advance(10_000);
    expect(fn).not.toHaveBeenCalled();
  });
});

describe('an idle task that waits again', () => {
  it('is looked at on the next poll, not in a timer loop (the stills prefetch spun every 4 ms)', () => {
    vi.useFakeTimers();
    const a = createActivity(document, { quietMs: 1000 });
    let runs = 0;
    const again = () => { runs += 1; a.whenIdle('stills', again, { quietMs: 1000 }); };
    a.whenIdle('stills', again, { quietMs: 1000 });
    vi.advanceTimersByTime(10_000);
    expect(runs).toBeGreaterThan(0);
    expect(runs).toBeLessThanOrEqual(11);
    vi.useRealTimers();
  });

  it('a cancel lets go of its own wait, not a later one under the same key', () => {
    vi.useFakeTimers();
    const a = createActivity(document, { quietMs: 1000 });
    const first = vi.fn();
    const second = vi.fn();
    const cancelFirst = a.whenIdle('k', first);
    a.whenIdle('k', second);
    cancelFirst();
    vi.advanceTimersByTime(5000);
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });
});
