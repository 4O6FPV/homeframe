/**
 * The suite's wall clock: every test starts at the same instant, in the same
 * time zone, whatever the house server's clock says.
 *
 * The window face is night from 23:00 and the morning brief from 05:00, by the
 * clock; a test that rendered it without saying when passed all afternoon and
 * failed every evening (five window tests, 2026-11-27). A suite that is green
 * or red by the hour it runs proves nothing, so the hour is not left to chance:
 *
 *  - the time zone is set in vitest.config.js (`HOMEFRAME_TEST_TZ`, default UTC);
 *  - `Date` is the real Date shifted so that each test file starts at
 *    `HOMEFRAME_TEST_CLOCK` (default below). It still ticks, so code that
 *    measures an interval with Date.now() under real timers sees real time
 *    pass, and a test's pin is undone before the next test. It never goes back
 *    to the start between tests: module state and a reply still in flight from
 *    the last test carry its times, and a clock rewound under them made a
 *    music-mode push look older than the one held (dropped as stale).
 *
 * A test that cares what time it is says so: `pinClock('2026-10-28T23:30:00')`
 * under real timers, or `vi.useFakeTimers()` + `vi.setSystemTime()` (fake timers
 * start from this clock, and `vi.useRealTimers()` hands it back).
 *
 * The guard: ci.sh runs the frontend tests a second time at another instant and
 * zone (night, a DST change, far from UTC). A test that leans on the default
 * here instead of pinning what it needs is red there.
 */

const NativeDate = Date;

/** A Wednesday at noon: not night, not the morning brief, no DST change near. */
export const DEFAULT_TEST_CLOCK = '2026-10-28T12:00:00';

const START = process.env.HOMEFRAME_TEST_CLOCK || DEFAULT_TEST_CLOCK;

function offsetTo(instant) {
  const t = instant instanceof NativeDate ? instant.getTime() : new NativeDate(instant).getTime();
  if (Number.isNaN(t)) throw new TypeError(`test clock: not a time: ${instant}`);
  return t - NativeDate.now();
}

/** The file's own clock: START when this module loaded, ticking since. */
const BASE_OFFSET = offsetTo(START);
let offset = BASE_OFFSET;
const now = () => NativeDate.now() + offset;

/** The real Date, read from the test clock: `new Date()`, `Date()` and `Date.now()`. */
export const TestDate = new Proxy(NativeDate, {
  construct(target, args, newTarget) {
    return Reflect.construct(target, args.length ? args : [now()], newTarget);
  },
  apply() {
    return new NativeDate(now()).toString();
  },
  get(target, prop, receiver) {
    return prop === 'now' ? now : Reflect.get(target, prop, receiver);
  },
});

/* `vi.setSystemTime` without fake timers swaps in vitest's own MockDate, and
 * `vi.useRealTimers` then restores the native Date it captured before this
 * file ran: put the test clock back whenever the native one is showing. */
function install() {
  if (globalThis.Date === NativeDate) globalThis.Date = TestDate;
}

/** Set the clock (still ticking) for the rest of this test. Under fake timers use vi.setSystemTime. */
export function pinClock(instant) {
  install();
  if (globalThis.Date !== TestDate) {
    throw new Error('pinClock: fake timers or vi.setSystemTime own Date here; use vi.setSystemTime');
  }
  offset = offsetTo(instant);
}

/** Undo a test's pin, back on the file's clock: before every test (test-setup.js). */
export function resetClock() {
  install();
  offset = BASE_OFFSET;
}

/** What the suite runs at, for the test that checks the clock is in effect. */
export function testClockStart() {
  return { start: START, timeZone: process.env.TZ };
}

resetClock();
