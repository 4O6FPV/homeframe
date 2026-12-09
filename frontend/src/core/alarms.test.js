import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  getAlarms, localRings, localTime, nextRing, nextUpcoming, onAlarms, rawNextOccurrence, resetAlarms, ringingOn, serverNow, setAlarms,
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

describe('ringing from the rules with the server away for days (#187)', () => {
  const T = Date.UTC(2026, 10, 2, 5, 0); // Monday 2 November 2026, 05:00 UTC
  const DAY = 86_400_000;
  const work = { id: 'work', time: '06:30', days: [0, 1, 2, 3, 4], enabled: true, panels: ['bedside'], sound: 'classic', sounds: [] };
  const daily = { ...work, id: 'daily', days: [0, 1, 2, 3, 4, 5, 6] };
  const gym = { ...work, id: 'gym', days: [], enabled: true };
  const stamped = (alarms, extra = {}) => setAlarms({
    type: 'alarms', revision: 1, now: T, zone: 'UTC', covered_ms: 2 * DAY, alarms, ringing: [],
    upcoming: alarms.map((a) => ({ alarm_id: a.id, at: T + 90 * 60_000, panels: a.panels, sound: a.sound })), ...extra,
  }, T);
  const at = (days, hh, mm, extra = 0) => Date.UTC(2026, 10, 2 + days, hh, mm) + extra;

  it('rings a daily alarm on the fourth day, with its own 30 minutes', () => {
    stamped([daily]);
    expect(localRings('bedside', getAlarms(), at(4, 6, 30, 30_000)).map((r) => [r.alarm_id, r.occurrence_at, r.local]))
      .toEqual([['daily', at(4, 6, 30), true]]);
    expect(localRings('bedside', getAlarms(), at(4, 6, 30, 10_000))).toEqual([]);
    expect(localRings('bedside', getAlarms(), at(4, 7, 0, 1000))).toEqual([]);
  });

  it('keeps to the alarm\'s days: nothing on a Saturday for a weekday alarm', () => {
    stamped([work]);
    expect(localRings('bedside', getAlarms(), at(5, 6, 30, 30_000))).toEqual([]);
    expect(localRings('bedside', getAlarms(), at(7, 6, 30, 30_000))).toHaveLength(1);
  });

  it('leaves a one-off to `upcoming`, an alarm that is off, and another panel\'s', () => {
    stamped([gym, { ...daily, id: 'off', enabled: false }, { ...daily, id: 'hall', panels: ['hall'] }]);
    expect(localRings('bedside', getAlarms(), at(4, 6, 30, 30_000))).toEqual([]);
  });

  it('takes the server\'s word within its reach for an alarm it did not name (away, skipped)', () => {
    stamped([daily], { upcoming: [] });
    expect(localRings('bedside', getAlarms(), at(1, 6, 30, 30_000))).toEqual([]);
    expect(localRings('bedside', getAlarms(), at(3, 6, 30, 30_000))).toHaveLength(1);
  });

  it('keeps the house\'s zone and its daylight saving', () => {
    // 6:30 in Los Angeles is 14:30 UTC on Monday 9 November (PST).
    stamped([work], { zone: 'America/Los_Angeles' });
    expect(localRings('bedside', getAlarms(), at(7, 14, 30, 30_000)).map((r) => r.occurrence_at)).toEqual([at(7, 14, 30)]);
    expect(localRings('bedside', getAlarms(), at(7, 13, 30, 30_000))).toEqual([]);
  });

  it('a ring started with a snooze that ended the day before is not held by it', () => {
    stamped([daily]);
    const resumed = new Map([['daily', at(3, 6, 40)]]);
    expect(localRings('bedside', getAlarms(), at(4, 6, 30, 30_000), resumed)).toHaveLength(1);
  });

  describe('the next ring to name (#217)', () => {
    const next = (nowMs) => nextRing('bedside', getAlarms(), nowMs);

    it('is the server\'s while the ring it named is still to come', () => {
      stamped([daily]);
      expect(next(T + 60_000)).toEqual({ alarm_id: 'daily', at: T + 90 * 60_000 });
    });

    it('is worked out from the rule once the ring the server named has passed', () => {
      stamped([daily]);
      expect(next(at(0, 6, 31))).toEqual({ alarm_id: 'daily', at: at(1, 6, 30) });
      expect(next(at(4, 9, 0))).toEqual({ alarm_id: 'daily', at: at(5, 6, 30) });
    });

    it('keeps to the alarm\'s days and the house\'s zone', () => {
      stamped([work]);
      // Friday 6 November after its ring: Monday's is next.
      expect(next(at(4, 7, 0)).at).toBe(at(7, 6, 30));
      stamped([work], { zone: 'America/Los_Angeles', revision: 2 });
      expect(next(at(4, 15, 0)).at).toBe(at(7, 14, 30));
    });

    it('takes the server\'s word within its reach for an alarm it did not name', () => {
      stamped([daily], { upcoming: [] });
      expect(next(at(1, 6, 0))).toBeNull();
      expect(next(at(3, 6, 0))).toEqual({ alarm_id: 'daily', at: at(3, 6, 30) });
    });

    it('names the earliest of several, and leaves a one-off, an alarm that is off and another panel\'s', () => {
      stamped([daily, { ...work, id: 'late', time: '09:00' }, { ...daily, id: 'off', time: '01:00', enabled: false },
        { ...daily, id: 'hall', time: '02:00', panels: ['hall'] }]);
      expect(next(at(4, 7, 0))).toEqual({ alarm_id: 'late', at: at(4, 9, 0) });
      // A one-off whose time has passed unanswered stays named, as before.
      stamped([gym], { revision: 3 });
      expect(next(at(4, 7, 0))).toEqual(nextUpcoming('bedside'));
    });
  });
});
