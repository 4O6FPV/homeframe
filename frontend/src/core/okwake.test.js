import { describe, expect, it } from 'vitest';

import { okWakeFace, okWakeStage, okWakeWindow, validSchedule } from './okwake.js';

/* The stages by the wall clock (#136). Node re-reads TZ when it is assigned,
 * so a test can stand in New York for its length (as window-time.test.js). */
const ZONE = process.env.TZ;
function inZone(tz, fn) {
  process.env.TZ = tz;
  try {
    return fn();
  } finally {
    process.env.TZ = ZONE;
  }
}

const SCHOOL = { weekday: '07:00', weekend: '08:00', start: '19:00', almost_minutes: 15, ok_minutes: 30 };
// Local wall time, in whatever zone the test stands in. 27 July 2026 is a Monday.
const at = (...parts) => new Date(...parts).getTime();
const stage = (...parts) => okWakeStage(SCHOOL, at(...parts));

describe('a night', () => {
  it('runs moon, rising sun, sun, across midnight', () => {
    expect(stage(2026, 6, 27, 18, 59, 59)).toBe(null);
    expect(stage(2026, 6, 27, 19, 0, 0)).toBe('night');
    expect(stage(2026, 6, 27, 23, 59, 59)).toBe('night');
    expect(stage(2026, 6, 28, 0, 0, 0)).toBe('night');
    expect(stage(2026, 6, 28, 6, 44, 59)).toBe('night');
    expect(stage(2026, 6, 28, 6, 45, 0)).toBe('almost');
    expect(stage(2026, 6, 28, 6, 59, 59)).toBe('almost');
    expect(stage(2026, 6, 28, 7, 0, 0)).toBe('ok');
    expect(stage(2026, 6, 28, 7, 29, 59)).toBe('ok');
    expect(stage(2026, 6, 28, 7, 30, 0)).toBe(null);
    expect(stage(2026, 6, 28, 12, 0, 0)).toBe(null);
  });

  it('takes its wake time from the morning it ends on', () => {
    // Friday evening's night ends on Saturday: the weekend's time.
    expect(stage(2026, 7, 1, 7, 10)).toBe('night');
    expect(stage(2026, 7, 1, 7, 50)).toBe('almost');
    expect(stage(2026, 7, 1, 8, 0)).toBe('ok');
    expect(stage(2026, 7, 2, 8, 10)).toBe('ok'); // Sunday
    // Sunday evening's ends on Monday: a school day's.
    expect(stage(2026, 7, 3, 7, 10)).toBe('ok');
    expect(stage(2026, 7, 3, 7, 40)).toBe(null);
  });

  it('has no almost-time picture when its lead is zero', () => {
    const plain = { ...SCHOOL, almost_minutes: 0 };
    expect(okWakeStage(plain, at(2026, 6, 28, 6, 59, 59))).toBe('night');
    expect(okWakeStage(plain, at(2026, 6, 28, 7, 0))).toBe('ok');
  });

  it('starts the same morning when its start is before the wake time', () => {
    const early = { ...SCHOOL, start: '05:00' };
    expect(okWakeStage(early, at(2026, 6, 28, 4, 59))).toBe(null);
    expect(okWakeStage(early, at(2026, 6, 28, 5, 0))).toBe('night');
    expect(okWakeStage(early, at(2026, 6, 27, 21, 0))).toBe(null);
  });

  it('is nothing without a whole schedule', () => {
    expect(validSchedule(SCHOOL)).toBe(true);
    for (const broken of [null, {}, { ...SCHOOL, start: null }, { ...SCHOOL, weekday: '7am' }, { ...SCHOOL, weekend: '25:00' }]) {
      expect(validSchedule(broken)).toBe(false);
      expect(okWakeStage(broken, at(2026, 6, 28, 3, 0))).toBe(null);
      expect(okWakeFace(broken, at(2026, 6, 28, 3, 0))).toBe(null);
      expect(okWakeWindow(broken, new Date(2026, 6, 28))).toBe(null);
    }
  });
});

describe('a DST change', () => {
  it('keeps seven at seven on the morning the clocks go forward (a 23 h day)', () => inZone('America/New_York', () => {
    expect(new Date(2026, 2, 8, 0).getTimezoneOffset()).toBe(300); // the zone took
    expect(new Date(2026, 2, 8, 12).getTimezoneOffset()).toBe(240);
    // Sunday 8 March 2026: the weekend's 08:00.
    const night = okWakeWindow(SCHOOL, new Date(2026, 2, 8));
    expect(new Date(night.start).getHours()).toBe(19);
    expect(new Date(night.wake).getHours()).toBe(8);
    expect((night.wake - night.start) / 3_600_000).toBe(12); // 13 h on the clock, 12 h long
    expect(stage(2026, 2, 7, 19, 0)).toBe('night');
    expect(stage(2026, 2, 8, 3, 30)).toBe('night');
    expect(stage(2026, 2, 8, 7, 44)).toBe('night');
    expect(stage(2026, 2, 8, 7, 45)).toBe('almost');
    expect(stage(2026, 2, 8, 8, 0)).toBe('ok');
    expect(stage(2026, 2, 8, 8, 30)).toBe(null);
    // Monday's 07:00, the first school day on summer time.
    expect(stage(2026, 2, 9, 6, 59)).toBe('almost');
    expect(stage(2026, 2, 9, 7, 0)).toBe('ok');
  }));

  it('keeps seven at seven on the morning the clocks go back (a 25 h day)', () => inZone('America/New_York', () => {
    expect(new Date(2026, 10, 1, 0).getTimezoneOffset()).toBe(240);
    expect(new Date(2026, 10, 2, 0).getTimezoneOffset()).toBe(300);
    // Sunday 1 November 2026.
    const night = okWakeWindow(SCHOOL, new Date(2026, 10, 1));
    expect((night.wake - night.start) / 3_600_000).toBe(14);
    // 01:30 comes twice; both are night.
    const first = at(2026, 10, 1, 0, 30) + 3_600_000;
    expect(okWakeStage(SCHOOL, first)).toBe('night');
    expect(okWakeStage(SCHOOL, first + 3_600_000)).toBe('night');
    expect(stage(2026, 10, 1, 7, 44)).toBe('night');
    expect(stage(2026, 10, 1, 8, 0)).toBe('ok');
    expect(stage(2026, 10, 2, 7, 0)).toBe('ok');
  }));

  it('reads the same in a zone east of Greenwich', () => inZone('Australia/Sydney', () => {
    expect(stage(2026, 6, 27, 19, 0)).toBe('night');
    expect(stage(2026, 6, 28, 7, 0)).toBe('ok');
    expect(stage(2026, 7, 1, 7, 30)).toBe('night'); // Saturday
  }));
});

describe('the picture while the server rests the screen on the clock', () => {
  const face = (...parts) => okWakeFace(SCHOOL, at(...parts));

  it('is the clock\'s own stage inside a night', () => {
    expect(face(2026, 6, 27, 22, 0)).toBe('night');
    expect(face(2026, 6, 28, 6, 50)).toBe('almost');
    expect(face(2026, 6, 28, 7, 10)).toBe('ok');
  });

  it('is the moon when the room went to sleep before the start', () => {
    expect(face(2026, 6, 27, 18, 20)).toBe('night');
    expect(face(2026, 6, 27, 14, 0)).toBe('night');
  });

  it('keeps the sun when the OK time ran out and no word came', () => {
    expect(face(2026, 6, 28, 7, 30)).toBe('ok');
    expect(face(2026, 6, 28, 9, 0)).toBe('ok');
  });
});
