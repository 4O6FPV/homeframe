/**
 * The window's full calendar as a family calendar (#57): the legend and its
 * toggles, List or Side by side, the board's default, and a phone's list.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetPeople, loadPeople } from '../core/people.js';
import { _resetCalendarView, hiddenCalendars } from '../widgets/calendar-people.js';
import { calendarSheet } from './window-house.js';

// The side-by-side view's stylesheet never loads in jsdom: ready at once here.
vi.mock('../widgets/calendar-people.js', async (original) => ({ ...(await original()), styled: () => Promise.resolve() }));

const ALEX = { id: 'person_alex', entity_id: 'person.alex', name: 'Alex', colour: '#112233', calendars: ['calendar.alex'] };
const SAM = { id: 'local_sam', entity_id: '', name: 'Sam', colour: '#445566', calendars: ['calendar.sam'], local: true };
const CALENDARS = ['calendar.alex', 'calendar.sam', 'calendar.house'];

// Late today, here: still to come at either of the test clocks (noon, 01:45).
const today = (h) => {
  const d = new Date();
  d.setHours(h, 0, 0, 0);
  return d.toISOString();
};
const EVENTS = [
  { summary: 'Dentist', uid: 'd', start: today(20), end: today(21), entity_id: 'calendar.alex' },
  { summary: 'Offsite', start: today(21), end: today(22), entity_id: 'calendar.sam' },
  { summary: 'Dinner', start: today(22), end: today(23), entity_id: 'calendar.alex' },
  { summary: 'Dinner', start: today(22), end: today(23), entity_id: 'calendar.sam' },
];
const nameOf = (id) => ({ 'calendar.house': 'House' }[id] ?? id);

function mount(built) {
  const host = document.createElement('div');
  host.append(...built.sections);
  document.body.append(host);
  return host;
}

async function opened(options = {}, events = EVENTS) {
  const api = { getCalendarEvents: vi.fn().mockResolvedValue(events) };
  const built = calendarSheet(api, CALENDARS, nameOf, options);
  const root = mount(built);
  await built.start();
  return { built, root };
}

const names = (root) => [...root.querySelectorAll('.hd-win__row-name')].map((n) => n.textContent);
const chip = (root, text) => [...root.querySelectorAll('.hd-win__chip')].find((c) => c.textContent === text);

beforeEach(async () => {
  _resetPeople();
  _resetCalendarView();
  await loadPeople(async () => ({ ok: true, json: async () => ({ people: [ALEX, SAM] }) }));
});

afterEach(() => {
  document.body.replaceChildren();
  _resetPeople();
  _resetCalendarView();
});

describe('the full calendar, for a family', () => {
  it('a legend of whose color is whose, and each row names its person', async () => {
    const { root } = await opened();
    const legend = root.querySelector('.hd-win__agenda-legend');
    expect(legend.hidden).toBe(false);
    expect([...legend.querySelectorAll('.hd-callegend__name')].map((n) => n.textContent)).toEqual(['Alex', 'Sam', 'Family']);
    const levels = [...root.querySelectorAll('.hd-win__row-level')].map((n) => n.textContent);
    expect(levels).toEqual(['Alex', 'Sam', 'Alex', 'Sam']);
  });

  it('a tap on a name hides their rows on this screen, until tapped again', async () => {
    const board = { id: 'kitchen' };
    const { root } = await opened({ board });
    root.querySelector('[data-lane="person:local_sam"]').click();
    expect(names(root)).toEqual(['Dentist', 'Dinner']);
    expect(hiddenCalendars(board).has('calendar.sam')).toBe(true);
    root.querySelector('[data-lane="person:local_sam"]').click();
    expect(names(root)).toEqual(['Dentist', 'Offsite', 'Dinner', 'Dinner']);
  });

  it('opens with the board\'s hidden calendars hidden', async () => {
    const { root } = await opened({ board: { id: 'kitchen', calendar_hidden: ['calendar.alex'] } });
    expect(names(root)).toEqual(['Offsite', 'Dinner']);
    expect(root.querySelector('[data-lane="person:person_alex"]').getAttribute('aria-pressed')).toBe('false');
  });

  it('everyone hidden says so rather than "nothing on"', async () => {
    const { root } = await opened({ board: { id: 'k', calendar_hidden: CALENDARS } });
    expect(root.querySelector('.hd-win__agenda').textContent).toBe('Every calendar is hidden: tap a name to show it');
  });

  it('Side by side: a column a person, the dinner they share once across them', async () => {
    const { root } = await opened();
    chip(root, 'Side by side').click();
    expect(chip(root, 'Side by side').getAttribute('aria-pressed')).toBe('true');
    // Its code is fetched the first time it is shown (NFR-2).
    await vi.waitFor(() => expect(root.querySelector('.hd-calpeople')).not.toBeNull());
    const grid = root.querySelector('.hd-calpeople');
    expect([...grid.querySelectorAll('.hd-calpeople__who')].map((n) => n.textContent)).toEqual(['Alex', 'Sam', 'Family']);
    const day = grid.querySelector('.hd-calpeople__day');
    expect(day.querySelector('.hd-calpeople__shared').textContent).toContain('Dinner');
    const [alex, sam] = day.querySelectorAll('.hd-calpeople__col');
    expect(alex.textContent).toContain('Dentist');
    expect(sam.textContent).toContain('Offsite');
    chip(root, 'List').click();
    expect(root.querySelector('.hd-calpeople')).toBeNull();
  });

  it('opens the way it was left on this screen', async () => {
    const first = await opened();
    chip(first.root, 'Side by side').click();
    first.built.destroy();
    document.body.replaceChildren();
    const again = await opened();
    await vi.waitFor(() => expect(again.root.querySelector('.hd-calpeople')).not.toBeNull());
    chip(again.root, 'List').click();
  });

  it('a phone has the list only', async () => {
    const { root } = await opened({ sideBySide: false });
    expect(chip(root, 'Side by side')).toBeUndefined();
    expect(root.querySelector('.hd-callegend')).not.toBeNull();
  });

  it('one calendar: no legend and no choice of view', async () => {
    const api = { getCalendarEvents: vi.fn().mockResolvedValue([EVENTS[0]]) };
    const built = calendarSheet(api, ['calendar.alex'], nameOf);
    const root = mount(built);
    await built.start();
    expect(root.querySelector('.hd-win__agenda-legend').hidden).toBe(true);
    expect(root.querySelector('.hd-win__row-level')).toBeNull();
  });
});
