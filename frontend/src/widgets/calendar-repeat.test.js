/**
 * How an event repeats (#129): the editor's choices as a rule, a calendar's
 * rule back as choices, and the rule in words.
 */
import { describe, expect, it } from 'vitest';

import {
  clampUntil, describeRule, isRepeating, lastOfMonth, noRepeat, nthOfMonth, repeatFromRule, ruleFor, ruleParts, untilValue,
} from './calendar-repeat.js';

const TUE = new Date(2026, 6, 14, 17, 0); // the second Tuesday of July 2026, 5 PM here
const LAST_FRI = new Date(2026, 6, 31, 9, 0); // the last Friday of July

describe('the rule for the editor\'s choices', () => {
  it('none is no rule', () => {
    expect(ruleFor(noRepeat(TUE), TUE, false)).toBeNull();
  });

  it('daily, every n, and a number of times', () => {
    expect(ruleFor({ ...noRepeat(TUE), freq: 'daily' }, TUE, false)).toBe('FREQ=DAILY');
    expect(ruleFor({ ...noRepeat(TUE), freq: 'daily', interval: 3, ends: 'count', count: 5 }, TUE, false))
      .toBe('FREQ=DAILY;INTERVAL=3;COUNT=5');
  });

  it('weekly on the days picked, in the week\'s order, the start\'s own day when none is', () => {
    expect(ruleFor({ ...noRepeat(TUE), freq: 'weekly', days: [4, 2] }, TUE, false)).toBe('FREQ=WEEKLY;BYDAY=TU,TH');
    expect(ruleFor({ ...noRepeat(TUE), freq: 'weekly', days: [] }, TUE, false)).toBe('FREQ=WEEKLY;BYDAY=TU');
  });

  it('monthly on the date, on its weekday\'s place, or on the last one', () => {
    expect(ruleFor({ ...noRepeat(TUE), freq: 'monthly' }, TUE, false)).toBe('FREQ=MONTHLY;BYMONTHDAY=14');
    expect(ruleFor({ ...noRepeat(TUE), freq: 'monthly', monthBy: 'weekday' }, TUE, false)).toBe('FREQ=MONTHLY;BYDAY=2TU');
    expect(ruleFor({ ...noRepeat(LAST_FRI), freq: 'monthly', monthBy: 'last' }, LAST_FRI, false)).toBe('FREQ=MONTHLY;BYDAY=-1FR');
    expect(nthOfMonth(TUE)).toBe(2);
    expect(lastOfMonth(LAST_FRI)).toBe(true);
    expect(lastOfMonth(TUE)).toBe(false);
  });

  it('until a date: the date for all day, the end of that day here in UTC when timed', () => {
    const until = new Date(2027, 5, 30);
    expect(ruleFor({ ...noRepeat(TUE), freq: 'yearly', ends: 'until', until }, TUE, true)).toBe('FREQ=YEARLY;UNTIL=20270630');
    const timed = untilValue(until, false);
    expect(timed).toMatch(/^\d{8}T\d{6}Z$/);
    // Whatever the zone, it is the last second of June 30th here.
    const back = new Date(`${timed.slice(0, 4)}-${timed.slice(4, 6)}-${timed.slice(6, 8)}T${timed.slice(9, 11)}:${timed.slice(11, 13)}:${timed.slice(13, 15)}Z`);
    expect([back.getFullYear(), back.getMonth(), back.getDate(), back.getHours(), back.getMinutes()]).toEqual([2027, 5, 30, 23, 59]);
  });

  it('a last day is never before the event\'s first', () => {
    expect(clampUntil(new Date(2026, 6, 1), TUE)).toEqual(new Date(2026, 6, 14));
  });
});

describe('a calendar\'s rule as the editor\'s choices', () => {
  it('reads what the editor makes, and makes it again', () => {
    for (const rule of ['FREQ=WEEKLY;BYDAY=TU,TH', 'FREQ=MONTHLY;BYDAY=2TU', 'FREQ=DAILY;INTERVAL=2;COUNT=10', 'FREQ=MONTHLY;BYMONTHDAY=14']) {
      expect(ruleFor(repeatFromRule(rule, TUE), TUE, false)).toBe(rule);
    }
  });

  it('a UTC UNTIL is the day it falls on here', () => {
    const repeat = repeatFromRule('RRULE:FREQ=WEEKLY;BYDAY=TU;UNTIL=20270101T075959Z', TUE);
    expect(repeat.ends).toBe('until');
    expect(repeat.until).toEqual(new Date(new Date(Date.UTC(2027, 0, 1, 7, 59, 59)).toDateString()));
  });

  it('a rule it cannot show is kept whole, as custom', () => {
    const rule = 'FREQ=MONTHLY;BYDAY=TU,TH;BYSETPOS=-1';
    const repeat = repeatFromRule(rule, TUE);
    expect(repeat.custom).toBe(rule);
    expect(ruleFor(repeat, TUE, false)).toBe(rule);
  });

  it('nothing it knows is no repeat', () => {
    expect(repeatFromRule('', TUE).freq).toBe('none');
    expect(repeatFromRule('FREQ=HOURLY', TUE).freq).toBe('none');
    expect(ruleParts('rrule:freq=daily;count=2')).toEqual({ FREQ: 'DAILY', COUNT: '2' });
  });
});

describe('a rule in words', () => {
  it('says how often, on which days, and until when', () => {
    expect(describeRule('FREQ=DAILY', TUE)).toBe('Every day');
    expect(describeRule('FREQ=DAILY;INTERVAL=2', TUE)).toBe('Every 2 days');
    expect(describeRule('FREQ=WEEKLY;BYDAY=MO,WE', TUE)).toBe('Every week on Monday and Wednesday');
    expect(describeRule('FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR', TUE)).toBe('Every weekday');
    expect(describeRule('FREQ=WEEKLY;INTERVAL=2', TUE)).toBe('Every 2 weeks on Tuesday');
    expect(describeRule('FREQ=MONTHLY;BYDAY=2TU', TUE)).toBe('Every month on the second Tuesday');
    expect(describeRule('FREQ=MONTHLY;BYDAY=-1FR', TUE)).toBe('Every month on the last Friday');
    expect(describeRule('FREQ=MONTHLY', TUE)).toBe('Every month on day 14');
    expect(describeRule('FREQ=YEARLY', TUE)).toBe('Every year on July 14');
    expect(describeRule('FREQ=DAILY;COUNT=5', TUE)).toBe('Every day, 5 times');
    expect(describeRule('FREQ=WEEKLY;BYDAY=TU;UNTIL=20261231', TUE)).toBe('Every week on Tuesday, until December 31');
    expect(describeRule('FREQ=WEEKLY;BYDAY=TU;UNTIL=20280101', TUE)).toBe('Every week on Tuesday, until January 1, 2028');
    expect(describeRule('', TUE)).toBe('');
  });

  it('an event is one of a series by its rule or its occurrence', () => {
    expect(isRepeating({ rrule: 'FREQ=DAILY' })).toBe(true);
    expect(isRepeating({ recurrence_id: '20260714' })).toBe(true);
    expect(isRepeating({ uid: 'x' })).toBe(false);
  });
});
