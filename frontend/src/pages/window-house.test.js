import { describe, expect, it } from 'vitest';

import { dayName, daysFromToday, personLine, whereLine } from './window-house.js';
import { agendaDays } from './window-calendar.js';

const now = new Date(2026, 9, 29, 10, 0); // Thursday 29 Oct, 10 AM

describe('agendaDays', () => {
  it('groups by day from today, all-day first, in time order', () => {
    const days = agendaDays([
      { summary: 'Finance date night', start: new Date(2026, 9, 30, 19).toISOString(), end: new Date(2026, 9, 30, 21).toISOString() },
      { summary: 'Sam working', start: new Date(2026, 9, 29, 14).toISOString(), end: new Date(2026, 9, 29, 17).toISOString() },
      { summary: 'Halloween', start: '2026-10-31', end: '2026-11-01' },
      { summary: 'Sam working', start: new Date(2026, 9, 30, 8).toISOString(), end: new Date(2026, 9, 30, 17).toISOString() },
    ], now);
    expect(days.map((d) => d.name)).toEqual(['Today', 'Tomorrow', dayName(new Date(2026, 9, 31), now)]);
    expect(days[1].items.map((i) => i.summary)).toEqual(['Sam working', 'Finance date night']);
    expect(days[2].items[0]).toMatchObject({ time: 'All day', allDay: true });
  });

  it('drops what has ended and shows a multi-day event on each of its days', () => {
    const days = agendaDays([
      { summary: 'Over', start: new Date(2026, 9, 29, 7).toISOString(), end: new Date(2026, 9, 29, 8).toISOString() },
      { summary: 'Trip', start: '2026-10-28', end: '2026-10-31' },
    ], now);
    expect(days.map((d) => d.items.map((i) => i.summary))).toEqual([['Trip'], ['Trip']]);
  });

  it('keeps to the window', () => {
    const far = new Date(2026, 10, 20, 9).toISOString();
    expect(agendaDays([{ summary: 'Later', start: far, end: far }], now, 14)).toEqual([]);
  });
});

describe('whereLine', () => {
  it('says where and since when', () => {
    const at = new Date(2026, 9, 29, 8, 5).toISOString();
    expect(whereLine({ state: 'home', last_changed: at }, now)).toMatch(/^Home since 8:05/);
    expect(whereLine({ state: 'not_home', last_changed: at }, now)).toMatch(/^Away since/);
    expect(whereLine({ state: 'Work', last_changed: at }, now)).toMatch(/^At Work since/);
    expect(whereLine({ state: 'home', last_changed: new Date(2026, 9, 26).toISOString() }, now)).toMatch(/^Home since \w+$/);
    expect(whereLine(undefined)).toBe('Not known');
  });
});

describe('personLine', () => {
  it('adds the phone battery when there is one', () => {
    const at = new Date(2026, 9, 29, 8, 5).toISOString();
    expect(personLine({ state: 'home', last_changed: at }, { state: '79.6' }, now)).toMatch(/^Home since 8:05.* · phone 80%$/);
    expect(personLine({ state: 'home', last_changed: at }, { state: 'unavailable' }, now)).not.toContain('phone');
    expect(personLine({ state: 'home', last_changed: at }, null, now)).not.toContain('phone');
  });
});

describe('the forecast from today', () => {
  it('drops a day that has ended, as just after midnight', () => {
    const now = new Date(2026, 10, 3, 0, 16);
    const daily = [
      { datetime: new Date(2026, 10, 2, 8).toISOString() },
      { datetime: new Date(2026, 10, 3, 8).toISOString() },
      { datetime: new Date(2026, 10, 4, 8).toISOString() },
    ];
    expect(daysFromToday(daily, now).map((d) => new Date(d.datetime).getDate())).toEqual([3, 4]);
    expect(daysFromToday(undefined, now)).toEqual([]);
  });
});
