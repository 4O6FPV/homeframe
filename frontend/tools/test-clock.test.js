/**
 * The suite's clock is in effect (test-clock.js): if a config change dropped
 * it, every test would read the server's clock again and pass or fail by the
 * hour, with nothing saying so. These assert the clock before anything else.
 */
import { describe, expect, it, vi } from 'vitest';
import { DEFAULT_TEST_CLOCK, TestDate, pinClock, testClockStart } from '../test-clock.js';

const { start, timeZone } = testClockStart();
const startMs = () => new TestDate(start).getTime();
let seen = 0; // the file clock as an earlier test left it

describe('the test clock', () => {
  it('runs every test in the suite zone, from the suite instant', () => {
    expect(timeZone).toBe(process.env.HOMEFRAME_TEST_TZ || 'UTC');
    expect(Intl.DateTimeFormat().resolvedOptions().timeZone).toBe(
      new Intl.DateTimeFormat(undefined, { timeZone }).resolvedOptions().timeZone,
    );
    expect(start).toBe(process.env.HOMEFRAME_TEST_CLOCK || DEFAULT_TEST_CLOCK);
    expect(globalThis.Date).toBe(TestDate);
    // From the start instant, ticking since the file loaded: seconds, not hours.
    expect(Date.now() - startMs()).toBeGreaterThanOrEqual(0);
    expect(Date.now() - startMs()).toBeLessThan(60_000);
  });

  it('is the real Date underneath, and it ticks', async () => {
    const before = Date.now();
    await new Promise((r) => setTimeout(r, 30));
    expect(Date.now() - before).toBeGreaterThanOrEqual(25);
    const d = new Date();
    expect(d).toBeInstanceOf(Date);
    expect(Object.prototype.toString.call(d)).toBe('[object Date]');
    expect(new Date(2026, 0, 2).getDate()).toBe(2);
    expect(Date.parse('2026-01-01T00:00:00Z')).toBe(1767225600000);
    expect(typeof Date()).toBe('string');
    seen = Date.now();
  });

  it('pins to the time a test asks for, and fake timers start from it', () => {
    pinClock('2026-03-08T02:30:00Z');
    expect(Math.abs(Date.now() - Date.parse('2026-03-08T02:30:00Z'))).toBeLessThan(1_000);
    vi.useFakeTimers();
    try {
      expect(Math.abs(Date.now() - Date.parse('2026-03-08T02:30:00Z'))).toBeLessThan(1_000);
    } finally {
      vi.useRealTimers();
    }
    expect(globalThis.Date).toBe(TestDate);
  });

  it('leaves vi.setSystemTime under real timers to vitest for the test that calls it', () => {
    vi.setSystemTime(new Date('2030-01-01T00:00:00Z'));
    expect(new Date().getUTCFullYear()).toBe(2030);
    vi.useRealTimers(); // restores vitest's native Date, not this clock
  });

  it('puts the next test back on the file clock whatever the last one did, never rewound', () => {
    expect(globalThis.Date).toBe(TestDate);
    expect(Date.now() - startMs()).toBeGreaterThanOrEqual(0);
    expect(Date.now() - startMs()).toBeLessThan(60_000);
    expect(Date.now()).toBeGreaterThanOrEqual(seen);
  });
});
