import { afterEach, describe, expect, it } from 'vitest';

import { _resetClockFormat, setClockFormat, shortTime } from '../core/format.js';
import { nextEventLines } from './window-day.js';
import { agendaDays } from './window-calendar.js';

/* The walls' times across a DST change and on a 24-hour clock (UI sign-off,
 * 2026-11-28). Node re-reads TZ when it is assigned, so a test can stand in
 * New York for its length. */
const ZONE = process.env.TZ;
function inZone(tz, fn) {
  process.env.TZ = tz;
  try {
    return fn();
  } finally {
    process.env.TZ = ZONE;
  }
}

afterEach(() => _resetClockFormat());

describe('a DST change', () => {
  it('lists an all-day event once on the fall-back day (25 h long)', () => inZone('America/New_York', () => {
    expect(new Date(2026, 10, 1, 0).getTimezoneOffset()).toBe(240); // the zone took
    expect(new Date(2026, 10, 2, 0).getTimezoneOffset()).toBe(300);
    const now = new Date(2026, 9, 31, 20, 0); // Sat 31 Oct, the evening before
    const days = agendaDays([{ summary: 'Clocks back', start: '2026-11-01', end: '2026-11-02' }], now);
    expect(days).toHaveLength(1);
    expect(days[0].items.map((i) => i.summary)).toEqual(['Clocks back']);
    expect(days[0].day.getHours()).toBe(0);
  }));

  it('a multi-day event across fall back is on each day once, at midnight', () => inZone('America/New_York', () => {
    const now = new Date(2026, 9, 30, 9, 0);
    const days = agendaDays([{ summary: 'Away', start: '2026-10-31', end: '2026-11-04' }], now);
    expect(days.map((d) => `${d.day.getDate()} ${d.day.getHours()}`)).toEqual(['31 0', '1 0', '2 0', '3 0']);
  }));

  it('"Tomorrow" is the calendar day after, on the 23 h day before spring forward', () => inZone('America/New_York', () => {
    const now = new Date(2027, 2, 13, 23, 30); // Sat 13 Mar 2027, 23:30
    const start = new Date(2027, 2, 14, 9, 0);
    const lines = nextEventLines([{ summary: 'Brunch', start: { dateTime: start.toISOString() }, end: { dateTime: new Date(2027, 2, 14, 11).toISOString() } }], now);
    expect(lines[0]).toMatch(/^Tomorrow: Brunch at 9/);
  }));
});

describe('a time in a sentence', () => {
  it('drops ":00" on a 12-hour clock and never on a 24-hour one', () => {
    const at8pm = new Date(2026, 10, 28, 20, 0);
    expect(shortTime(at8pm)).toMatch(/^8\s?PM$/);
    setClockFormat({ hour12: false });
    expect(shortTime(at8pm)).toBe('20:00');
    expect(shortTime(new Date(2026, 10, 28, 9, 0))).toBe('09:00');
  });
});

describe('an all-day event in the glance (#129)', () => {
  it('a bare date is the whole day here, never "at 12 AM", and a long one is today\'s', () => {
    inZone('America/Los_Angeles', () => {
      const now = new Date(2026, 11, 4, 9, 0);
      expect(nextEventLines([{ summary: 'Pajama day', start: '2026-12-04', end: '2026-12-05' }], now)).toEqual(['Today: Pajama day']);
      expect(nextEventLines([{ summary: 'Book fair', start: '2026-12-05', end: '2026-12-06' }], now)).toEqual(['Tomorrow: Book fair']);
      expect(nextEventLines([{ summary: 'Grandma visiting', start: '2026-12-03', end: '2026-12-06' }], now)).toEqual(['Today: Grandma visiting']);
    });
  });
});
