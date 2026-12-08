import { describe, expect, it, vi } from 'vitest';
import { createReloader, PERSON_LIMIT, STORM_LIMIT, STORM_WINDOW_MS } from './reload.js';

function memoryStorage() {
  const data = new Map();
  return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, String(v)) };
}

function harness({ idle = true } = {}) {
  let clock = 1_000_000;
  const waits = [];
  const timers = [];
  const activity = {
    whenIdle: (key, fn, opts) => { waits.push({ key, fn, opts }); if (idle) fn({ overdue: false }); },
  };
  const reload = vi.fn();
  const log = { warn: vi.fn() };
  const storage = memoryStorage();
  const reloader = createReloader({
    activity, storage, reload, log, random: () => 0.5, now: () => clock,
    setTimer: (fn, ms) => timers.push({ fn, ms }),
  });
  const fire = () => { while (timers.length) timers.shift().fn(); };
  return { reloader, reload, log, waits, timers, fire, advance: (ms) => { clock += ms; } };
}

describe('the reloader', () => {
  it('waits for the panel to be idle', () => {
    const h = harness({ idle: false });
    h.reloader.schedule('publish');
    h.fire();
    expect(h.waits).toHaveLength(1);
    expect(h.waits[0].opts.quietMs).toBe(30_000);
    expect(h.reload).not.toHaveBeenCalled();
    h.waits[0].fn({ overdue: false });
    expect(h.reload).toHaveBeenCalledTimes(1);
  });

  it('spreads a house-wide reload with jitter', () => {
    const h = harness();
    h.reloader.schedule('bundle', { jitterMs: 20_000 });
    expect(h.timers[0].ms).toBe(10_000);
    expect(h.reload).not.toHaveBeenCalled();
    h.fire();
    expect(h.reload).toHaveBeenCalledTimes(1);
  });

  it('a second request while one is pending is the same reload', () => {
    const h = harness({ idle: false });
    expect(h.reloader.schedule('a')).toBe(true);
    expect(h.reloader.schedule('b')).toBe(false);
    h.fire();
    expect(h.waits).toHaveLength(1);
  });

  it('a reload a person asked for is not dropped behind a waiting automatic one', () => {
    const h = harness({ idle: false });
    h.reloader.schedule('bundle');
    h.fire();
    expect(h.reloader.schedule('refresh', { by: 'person' })).toBe(true);
    h.fire();
    expect(h.reloader.pending).toBe('refresh');
    h.waits[1].fn({ overdue: false });
    expect(h.reload).toHaveBeenCalledTimes(1);
    // The automatic one's idle callback fires late: it must not reload again.
    h.waits[0].fn({ overdue: false });
    expect(h.reload).toHaveBeenCalledTimes(1);
  });

  it('an automatic reload does not replace a person-asked one, nor a second person one', () => {
    const h = harness({ idle: false });
    h.reloader.schedule('refresh', { by: 'person' });
    expect(h.reloader.schedule('bundle')).toBe(false);
    expect(h.reloader.schedule('again', { by: 'person' })).toBe(false);
  });

  it('refuses a reload storm, and says so', () => {
    const h = harness();
    for (let i = 0; i < STORM_LIMIT; i += 1) {
      h.reloader.now(`r${i}`);
      h.advance(60_000);
    }
    expect(h.reload).toHaveBeenCalledTimes(STORM_LIMIT);
    expect(h.reloader.now('again')).toBe(false);
    expect(h.reload).toHaveBeenCalledTimes(STORM_LIMIT);
    expect(h.log.warn).toHaveBeenLastCalledWith(expect.stringContaining('refused'));
    h.advance(STORM_WINDOW_MS);
    expect(h.reloader.now('later')).toBe(true);
  });

  it('a clock that went back (NTP, a Pi with no RTC) does not keep old reloads "recent"', () => {
    const h = harness();
    for (let i = 0; i < STORM_LIMIT; i += 1) h.reloader.now(`r${i}`);
    // The clock is corrected back by a day: the stamps now lie in the future.
    h.advance(-24 * 3600_000);
    expect(h.reloader.now('after the jump')).toBe(true);
  });

  it('a scheduled reload the storm guard refused is tried again, not dropped', () => {
    // A deploy's bundle reload refused after three earlier reloads used to be
    // lost: the panel ran the old build until its next reconnect.
    const h = harness();
    for (let i = 0; i < STORM_LIMIT; i += 1) h.reloader.now(`r${i}`);
    h.reloader.schedule('bundle');
    h.timers.shift().fn(); // the jitter
    expect(h.reload).toHaveBeenCalledTimes(STORM_LIMIT);
    expect(h.reloader.pending).toBe('bundle');
    // The retry waits for the window to pass, then the panel to be idle.
    expect(h.timers).toHaveLength(1);
    expect(h.timers[0].ms).toBeGreaterThan(STORM_WINDOW_MS - 1000);
    h.advance(h.timers[0].ms);
    h.timers.shift().fn();
    expect(h.reload).toHaveBeenCalledTimes(STORM_LIMIT + 1);
    expect(h.reloader.pending).toBe(null);
  });

  it('reloads a person asked for are not held to the runaway limit', () => {
    const h = harness();
    for (let i = 0; i < STORM_LIMIT + 3; i += 1) {
      expect(h.reloader.now(`p${i}`, { by: 'person' })).toBe(true);
      h.advance(1000);
    }
    expect(h.reload).toHaveBeenCalledTimes(STORM_LIMIT + 3);
  });

  it('automatic reloads still stop at the limit', () => {
    const h = harness();
    for (let i = 0; i < STORM_LIMIT; i += 1) h.reloader.now(`a${i}`);
    expect(h.reloader.now('auto')).toBe(false);
  });

  it('a person-asked reload after the automatic budget is spent still runs, and spends none of it', () => {
    const h = harness();
    for (let i = 0; i < STORM_LIMIT; i += 1) h.reloader.now(`a${i}`);
    expect(h.reloader.now('p', { by: 'person' })).toBe(true);
    h.advance(STORM_WINDOW_MS);
    expect(h.reloader.now('auto')).toBe(true);
    h.reloader.now('p2', { by: 'person' });
    h.reloader.now('p3', { by: 'person' });
    h.reloader.now('p4', { by: 'person' });
    expect(h.reloader.now('auto2')).toBe(true);
  });

  it('a person-asked scheduled reload runs through schedule', () => {
    const h = harness();
    for (let i = 0; i < STORM_LIMIT; i += 1) h.reloader.now(`a${i}`);
    h.reloader.schedule('directive', { by: 'person' });
    h.fire();
    expect(h.reload).toHaveBeenCalledTimes(STORM_LIMIT + 1);
  });

  it('the person ceiling refuses, and logs it', () => {
    const h = harness();
    for (let i = 0; i < PERSON_LIMIT; i += 1) h.reloader.now(`p${i}`, { by: 'person' });
    expect(h.reloader.now('p', { by: 'person' })).toBe(false);
    expect(h.reload).toHaveBeenCalledTimes(PERSON_LIMIT);
    expect(h.log.warn).toHaveBeenLastCalledWith(expect.stringContaining('refused'));
  });

  it('a storage that throws still reloads', () => {
    const reload = vi.fn();
    const storage = { getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('full'); } };
    const r = createReloader({ activity: { whenIdle: (k, fn) => fn({}) }, storage, reload, log: { warn: vi.fn() } });
    expect(r.now('a')).toBe(true);
    expect(r.now('p', { by: 'person' })).toBe(true);
    expect(reload).toHaveBeenCalledTimes(2);
  });
});
