import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  getAlarms, localTime, nextUpcoming, onAlarms, rawNextOccurrence, resetAlarms, ringingOn, serverNow, setAlarms,
} from './alarms.js';

const body = (revision, now, extra = {}) => ({ type: 'alarms', revision, now, alarms: [], upcoming: [], ringing: [], ...extra });

afterEach(() => resetAlarms());

describe('the alarms state', () => {
  it('takes a newer revision and drops a reply that crossed a push', () => {
    expect(setAlarms(body(3, 1_000))).toBe(true);
    expect(setAlarms(body(4, 2_000, { alarms: [{ id: 'a' }] }))).toBe(true);
    expect(setAlarms(body(3, 1_500))).toBe(false);
    expect(getAlarms().alarms).toEqual([{ id: 'a' }]);
    // The same revision again (a reconnect) is taken; an older copy of it is not.
    expect(setAlarms(body(4, 2_500))).toBe(true);
    expect(setAlarms(body(4, 2_400))).toBe(false);
  });

  it('takes a lower revision stamped later: the server restarted and counts again', () => {
    setAlarms(body(40, 5_000));
    expect(setAlarms(body(1, 9_000, { alarms: [{ id: 'b' }] }))).toBe(true);
    expect(getAlarms().revision).toBe(1);
  });

  it('tells its listeners, and ignores what is not a body', () => {
    const seen = vi.fn();
    const stop = onAlarms(seen);
    expect(setAlarms(null)).toBe(false);
    setAlarms(body(1, 1));
    expect(seen).toHaveBeenCalledTimes(1);
    stop();
    setAlarms(body(2, 2));
    expect(seen).toHaveBeenCalledTimes(1);
  });

  it('corrects for a screen whose clock is a minute out', () => {
    // The server says it is 10:00:00; this screen thinks 09:59:00.
    setAlarms(body(1, 36_000_000), 35_940_000);
    expect(serverNow(35_940_000)).toBe(36_000_000);
    expect(localTime(36_060_000)).toBe(36_000_000);
  });

  it('prints an alarm at its own minute on a screen a few seconds out', () => {
    // The screen is 1.5 s behind the server: a 10:00 alarm is not printed as 9:59 (#86).
    setAlarms(body(1, 36_000_000), 35_998_500);
    expect(localTime(36_000_000)).toBe(36_000_000);
    setAlarms(body(2, 36_000_000), 36_001_500);
    expect(localTime(36_000_000)).toBe(36_000_000);
  });
});

describe('what rings here', () => {
  const ring = (alarm_id, occurrence_at, panels, snoozed_until = null) => ({ alarm_id, occurrence_at, since: occurrence_at, snoozed_until, panels });

  it('only on the panels named, the earliest first, and not while snoozed', () => {
    setAlarms(body(1, 10_000, {
      ringing: [ring('late', 9_000, ['bedside']), ring('early', 8_000, ['bedside', 'kitchen']), ring('away', 7_000, ['kitchen']),
        ring('snoozed', 6_000, ['bedside'], 70_000)],
    }), 10_000);
    expect(ringingOn('bedside', getAlarms(), 10_000).map((r) => r.alarm_id)).toEqual(['early', 'late']);
    // The snooze runs out on the server's clock and it rings again.
    expect(ringingOn('bedside', getAlarms(), 70_000).map((r) => r.alarm_id)).toEqual(['snoozed', 'early', 'late']);
    expect(ringingOn(null, getAlarms(), 10_000)).toEqual([]);
  });

  it('the next alarm is the soonest one for this panel; a viewer sees the house', () => {
    setAlarms(body(1, 1, {
      upcoming: [{ alarm_id: 'k', at: 500, panels: ['kitchen'] }, { alarm_id: 'b', at: 900, panels: ['bedside'] }],
    }));
    expect(nextUpcoming('bedside').alarm_id).toBe('b');
    expect(nextUpcoming(null).alarm_id).toBe('k');
    expect(nextUpcoming('desk')).toBeNull();
  });

  it('works out an alarm\'s next time from its days alone (Monday is 0)', () => {
    // Monday 2 November 2026, 07:00.
    const now = new Date(2026, 10, 2, 7, 0);
    expect(rawNextOccurrence({ time: '06:30', days: [] }, now)).toEqual(new Date(2026, 10, 3, 6, 30));
    expect(rawNextOccurrence({ time: '07:30', days: [0] }, now)).toEqual(new Date(2026, 10, 2, 7, 30));
    expect(rawNextOccurrence({ time: '06:30', days: [5, 6] }, now)).toEqual(new Date(2026, 10, 7, 6, 30));
    expect(rawNextOccurrence({ time: 'soon' }, now)).toBeNull();
  });
});
