/**
 * A person's shift rotation on the family calendar (#129): the day's step,
 * counted by calendar days whatever the clocks do.
 */
import { describe, expect, it } from 'vitest';

import { calendarLanes } from './calendar-people.js';
import { dayShifts, laneShift, shiftOn } from './calendar-rotation.js';

const FOUR_ON = { start: '2026-11-01', steps: [{ label: 'On', days: 4 }, { label: 'Off', days: 4 }] };

describe('a shift rotation', () => {
  it('4 on, 4 off, by the day, both sides of its start', () => {
    const days = Array.from({ length: 10 }, (_, i) => shiftOn(FOUR_ON, new Date(2026, 10, 1 + i)));
    expect(days).toEqual(['On', 'On', 'On', 'On', 'Off', 'Off', 'Off', 'Off', 'On', 'On']);
    expect(shiftOn(FOUR_ON, new Date(2026, 9, 31))).toBe('Off');
  });

  it('any time of the day is that day, and a clock change moves nothing', () => {
    // US fall back is November 1st, spring forward March 14th, 2027: the
    // pattern is whole days on either side (133 days on: 133 % 8 = 5, "Off").
    expect(shiftOn(FOUR_ON, new Date(2026, 10, 1, 23, 59))).toBe('On');
    expect(shiftOn(FOUR_ON, new Date(2027, 2, 14, 0, 30))).toBe('Off');
    expect(shiftOn(FOUR_ON, new Date(2027, 2, 15, 12))).toBe('Off');
  });

  it('an unnamed step shows nothing, and nothing kept is nothing', () => {
    const rota = { start: '2026-12-01', steps: [{ label: 'Nights', days: 2 }, { label: '', days: 2 }] };
    expect(shiftOn(rota, new Date(2026, 11, 3))).toBe('');
    expect(shiftOn(null, new Date())).toBe('');
    expect(shiftOn({ start: 'soon', steps: [{ label: 'x', days: 1 }] }, new Date())).toBe('');
    expect(shiftOn({ start: '2026-12-01', steps: [] }, new Date())).toBe('');
  });

  it('is carried by a person\'s lane, and a day lists the lanes with one', () => {
    const lanes = calendarLanes(['calendar.alex', 'calendar.sam'], [
      { id: 'alex', name: 'Alex', colour: '#112233', calendars: ['calendar.alex'], rotation: FOUR_ON },
      { id: 'sam', name: 'Sam', colour: '#445566', calendars: ['calendar.sam'] },
    ]);
    expect(laneShift(lanes[0], new Date(2026, 10, 6))).toBe('Off');
    expect(laneShift(lanes[1], new Date(2026, 10, 6))).toBe('');
    expect(dayShifts(lanes, new Date(2026, 10, 2))).toEqual([{ name: 'Alex', colour: '#112233', label: 'On' }]);
    // Hidden on this screen: their shift is not listed either.
    expect(dayShifts(lanes, new Date(2026, 10, 2), new Set(['calendar.alex']))).toEqual([]);
  });
});
