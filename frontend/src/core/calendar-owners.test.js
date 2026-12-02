/**
 * Whose calendar is whose (#57): the lanes the legend, the side-by-side view
 * and the toggles are drawn from, and what one screen is hiding.
 */
import { afterEach, describe, expect, it } from 'vitest';

import { colourFor } from './calendar-owners.js';
import { setResting } from './rest.js';
import {
  FAMILY, _resetCalendarView, calendarLanes, eventShown, hiddenCalendars, laneEvents, laneHidden, onCalendarView,
  toggleLane,
} from '../widgets/calendar-people.js';

const ALEX = { id: 'person_alex', entity_id: 'person.alex', name: 'Alex', colour: '#112233', calendars: ['calendar.alex', 'calendar.alex_work'] };
const SAM = { id: 'person_sam', entity_id: 'person.sam', name: 'Sam', colour: null, calendars: ['calendar.sam', 'calendar.house'] };
// Kept by Homeframe alone: no entity id at all (a house without Home Assistant).
const MIA = { id: 'local_mia', entity_id: '', name: 'Mia', colour: '#445566', calendars: ['calendar.school', 'calendar.house'], kid: true };
const nameOf = (id) => ({ 'calendar.house': 'House', 'calendar.bins': 'Bins' }[id] ?? id);

afterEach(() => {
  _resetCalendarView();
  setResting(false);
});

describe('the lanes', () => {
  it('a calendar one person owns is their lane, in their color; the rest are the family', () => {
    const lanes = calendarLanes(
      ['calendar.alex', 'calendar.sam', 'calendar.house', 'calendar.bins', 'calendar.alex_work'],
      [ALEX, SAM, MIA], { nameOf },
    );
    expect(lanes.map((lane) => [lane.key, lane.name, lane.calendars])).toEqual([
      ['person:person_alex', 'Alex', ['calendar.alex', 'calendar.alex_work']],
      ['person:person_sam', 'Sam', ['calendar.sam']],
      // Sam and Mia both own the house calendar: shared, so the family's, with the unowned bins.
      [FAMILY, 'Family', ['calendar.house', 'calendar.bins']],
    ]);
    expect(lanes[0].colour).toBe('#112233');
    // No color of their own: their first calendar's.
    expect(lanes[1].colour).toBe(colourFor('calendar.sam'));
    // Mia's calendars are not on this view, so Mia has no lane.
    expect(lanes.some((lane) => lane.name === 'Mia')).toBe(false);
  });

  it('a person kept by Homeframe alone (no entity id) has a lane like anyone', () => {
    const lanes = calendarLanes(['calendar.school'], [MIA], { nameOf });
    expect(lanes).toEqual([{ key: 'person:local_mia', name: 'Mia', colour: '#445566', calendars: ['calendar.school'], person: true }]);
  });

  it('with nobody mapped each calendar is its own lane, named and colored as before', () => {
    const lanes = calendarLanes(['calendar.house', 'calendar.bins'], [], {
      nameOf, ownColour: (id) => (id === 'calendar.bins' ? '#abcdef' : ''),
    });
    expect(lanes.map((lane) => [lane.key, lane.name, lane.colour])).toEqual([
      ['calendar.house', 'House', colourFor('calendar.house')],
      ['calendar.bins', 'Bins', '#abcdef'],
    ]);
  });

  it('the Family lane never wears a person\'s color', () => {
    const lanes = calendarLanes(['calendar.alex', 'calendar.house'], [ALEX], {
      ownColour: (id) => (id === 'calendar.house' ? '#112233' : ''),
    });
    expect(lanes.map((lane) => lane.key)).toEqual(['person:person_alex', FAMILY]);
    expect(lanes[1].colour).not.toBe(lanes[0].colour);
  });

  it('no Family lane when every calendar has its one owner', () => {
    const lanes = calendarLanes(['calendar.alex', 'calendar.sam'], [ALEX, SAM], { nameOf });
    expect(lanes.map((lane) => lane.key)).toEqual(['person:person_alex', 'person:person_sam']);
  });
});

describe('the events by lane', () => {
  const lanes = calendarLanes(['calendar.alex', 'calendar.sam', 'calendar.bins'], [ALEX, SAM], { nameOf });

  it('the same happening on two people\'s calendars is one event of both lanes', () => {
    const entries = laneEvents([
      { summary: 'Dinner', start: '2026-07-15T18:00:00', end: '2026-07-15T20:00:00', entity_id: 'calendar.alex' },
      { summary: 'dinner ', start: '2026-07-15T18:00:00', end: '2026-07-15T20:00:00', entity_id: 'calendar.sam' },
      { summary: 'Bins out', start: '2026-07-16', end: '2026-07-17', entity_id: 'calendar.bins' },
      { summary: 'Elsewhere', start: '2026-07-16', end: '2026-07-17', entity_id: 'calendar.unknown' },
    ], lanes);
    expect(entries.map((e) => [e.raw.summary, e.lanes.map((l) => l.key)])).toEqual([
      ['Dinner', ['person:person_alex', 'person:person_sam']],
      ['Bins out', [FAMILY]],
    ]);
  });

  it('two events with different uids are two events, even at the same time', () => {
    const entries = laneEvents([
      { summary: 'Call', uid: 'a', start: '2026-07-15T09:00:00', end: '2026-07-15T10:00:00', entity_id: 'calendar.alex' },
      { summary: 'Call', uid: 'b', start: '2026-07-15T09:00:00', end: '2026-07-15T10:00:00', entity_id: 'calendar.sam' },
    ], lanes);
    expect(entries).toHaveLength(2);
  });

  it('a shared event shows while any of its calendars does', () => {
    const [entry] = laneEvents([
      { summary: 'Dinner', start: 'x', end: 'y', entity_id: 'calendar.alex' },
      { summary: 'Dinner', start: 'x', end: 'y', entity_id: 'calendar.sam' },
    ], lanes);
    expect(eventShown(entry, new Set(['calendar.alex']))).toBe(true);
    expect(eventShown(entry, new Set(['calendar.alex', 'calendar.sam']))).toBe(false);
  });
});

describe('what this screen hides', () => {
  const board = { id: 'kitchen', calendar_hidden: ['calendar.alex_work'] };
  const lanes = calendarLanes(['calendar.alex', 'calendar.alex_work', 'calendar.sam'], [ALEX, SAM]);

  it('starts at the board\'s default, and a tap hides or shows a whole lane', () => {
    const hidden = hiddenCalendars(board);
    expect([...hidden]).toEqual(['calendar.alex_work']);
    // Half of Alex's calendars hidden is Alex still showing.
    expect(laneHidden(lanes[0], hidden)).toBe(false);
    let told = 0;
    onCalendarView(() => { told += 1; });
    toggleLane(board, lanes[0]);
    expect(laneHidden(lanes[0], hiddenCalendars(board))).toBe(true);
    toggleLane(board, lanes[0]);
    expect([...hiddenCalendars(board)]).toEqual([]);
    expect(told).toBe(2);
  });

  it('is per board, and a changed default starts it over', () => {
    toggleLane(board, lanes[1]);
    expect(hiddenCalendars({ id: 'bedroom' }).size).toBe(0);
    expect(hiddenCalendars(board).has('calendar.sam')).toBe(true);
    expect([...hiddenCalendars({ id: 'kitchen', calendar_hidden: ['calendar.sam'] })]).toEqual(['calendar.sam']);
  });

  it('is for a while: once the screen has rested it is the board\'s default again', () => {
    toggleLane(board, lanes[1]);
    let told = 0;
    onCalendarView(() => { told += 1; });
    setResting(true);
    setResting(false);
    expect(told).toBe(1);
    expect([...hiddenCalendars(board)]).toEqual(['calendar.alex_work']);
  });

  it('a board with no default, or no board at all, hides nothing', () => {
    expect(hiddenCalendars(null).size).toBe(0);
    expect(hiddenCalendars({ id: 'x', calendar_hidden: 'calendar.a' }).size).toBe(0);
  });
});
