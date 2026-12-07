/**
 * The window's full calendar as a family calendar (#57): the legend and its
 * toggles, List or Side by side, the board's default, and a phone's list; a
 * shared event once in the list, and the month (#81).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetPeople, loadPeople } from '../core/people.js';
import { _resetCalendarView, hiddenCalendars } from '../widgets/calendar-people.js';
import { eventEditor } from './window-house.js';
import { calendarSheet, setCalendarMode } from './window-calendar.js';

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
  setCalendarMode('list');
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
    // The dinner on both their calendars is one row naming both (#81).
    expect(names(root)).toEqual(['Dentist', 'Offsite', 'Dinner']);
    expect(levels).toEqual(['Alex', 'Sam', 'Alex, Sam']);
    const dinner = root.querySelectorAll('.hd-win__agenda-dots')[2];
    expect([...dinner.children].map((dot) => dot.style.background)).toEqual(['rgb(17, 34, 51)', 'rgb(68, 85, 102)']);
  });

  it('a shared row opens the copy on a calendar this screen may change', async () => {
    const open = vi.fn();
    const events = [
      { ...EVENTS[2], uid: 'on-alex' },
      { ...EVENTS[3], uid: 'on-sam' },
    ];
    const api = { getCalendarEditable: vi.fn().mockResolvedValue({ events, editable: { 'calendar.sam': ['update'] } }) };
    const built = calendarSheet(api, CALENDARS, nameOf, { open });
    const root = mount(built);
    await built.start();
    // Its name holds the words it shows, in the order it shows them (WCAG
    // 2.5.3, Label in Name): a voice user says what they see.
    const row = root.querySelector('.hd-win__row-open');
    const words = (text) => text.replace(/[^\p{L}\p{N} ]/gu, '').replace(/ +/g, ' ').trim();
    expect(words(row.getAttribute('aria-label'))).toContain(words(row.textContent));
    expect(row.textContent).toContain(' Dinner ');
    root.querySelector('.hd-win__row-open').click();
    // The editor is code loaded on demand (issue 75): it opens once that is in.
    await eventEditor.load();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(open).toHaveBeenCalledTimes(1);
    // Sam's copy: Alex's calendar is read-only here.
    const sheet = mount(open.mock.calls[0][0]);
    expect(sheet.querySelector('.hd-win__event-note').textContent).toBe('calendar.sam');
  });

  it('a tap on a name shows only theirs on this screen (#129); Everyone brings the rest back', async () => {
    const board = { id: 'kitchen' };
    const { root } = await opened({ board });
    root.querySelector('[data-lane="person:local_sam"]').click();
    expect(names(root)).toEqual(['Offsite', 'Dinner']);
    expect(hiddenCalendars(board).has('calendar.alex')).toBe(true);
    root.querySelector('[data-lane="*"]').click();
    expect(names(root)).toEqual(['Dentist', 'Offsite', 'Dinner']);
  });

  it('a school feed is its own lane, and one that could not be read says how old it is (#129)', async () => {
    const states = {
      'calendar.house': { state: 'off', attributes: { own_lane: true, colour: '#e8796b', source: 'ics', error: 'down', read_at: new Date().toISOString() } },
    };
    const { root } = await opened({ states: () => states });
    const legend = root.querySelector('.hd-win__agenda-legend');
    expect([...legend.querySelectorAll('.hd-callegend__name')].map((n) => n.textContent)).toEqual(['Alex', 'Sam', 'House']);
    const trouble = root.querySelector('.hd-win__agenda-trouble');
    expect(trouble.hidden).toBe(false);
    expect(trouble.textContent).toMatch(/^House could not be read just now; showing what it said at /);
  });

  it('the day\'s meal beside it, and all-day events in a band at the top of the day (#129)', async () => {
    const day = new Date();
    const date = `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`;
    const tomorrow = new Date(day.getFullYear(), day.getMonth(), day.getDate() + 1);
    const next = `${tomorrow.getFullYear()}-${String(tomorrow.getMonth() + 1).padStart(2, '0')}-${String(tomorrow.getDate()).padStart(2, '0')}`;
    const events = [...EVENTS, { summary: 'Field trip', start: date, end: next, entity_id: 'calendar.house' }];
    const api = {
      getCalendarEvents: vi.fn().mockResolvedValue(events),
      mealWeek: vi.fn().mockResolvedValue({ days: [{ date, meals: [{ slot: 'lunch', title: 'Soup' }, { slot: 'dinner', title: 'Tacos' }] }] }),
    };
    const built = calendarSheet(api, CALENDARS, nameOf, { meals: true });
    const root = mount(built);
    await built.start();
    await new Promise((resolve) => setTimeout(resolve, 0));
    const first = root.querySelector('.hd-win__agenda-day');
    expect(first.querySelector('.hd-calday__meal').textContent).toBe('Dinner: Tacos');
    const band = first.querySelector('.hd-win__agenda-allday');
    expect(band.textContent).toContain('Field trip');
    // Before the day's timed rows, and with no time of its own: the band says "all day".
    expect(band.nextElementSibling.classList.contains('hd-win__rows')).toBe(true);
    expect(band.querySelector('.hd-win__agenda-time')).toBeNull();
  });

  it('a person\'s shift rotation is a line under each day (#129)', async () => {
    _resetPeople();
    const start = new Date();
    const iso = `${start.getFullYear()}-${String(start.getMonth() + 1).padStart(2, '0')}-${String(start.getDate()).padStart(2, '0')}`;
    await loadPeople(async () => ({ ok: true, json: async () => ({ people: [
      { ...ALEX, rotation: { start: iso, steps: [{ label: 'Nights', days: 1 }, { label: 'Off', days: 1 }] } }, SAM,
    ] }) }));
    const { root } = await opened();
    const first = root.querySelector('.hd-win__agenda-day');
    expect(first.querySelector('.hd-calday__shifts').textContent).toBe('Alex: Nights');
  });

  it('no meal plan, or a board without meals: nothing asked', async () => {
    const api = { getCalendarEvents: vi.fn().mockResolvedValue(EVENTS), mealWeek: vi.fn() };
    const built = calendarSheet(api, CALENDARS, nameOf, {});
    mount(built);
    await built.start();
    expect(api.mealWeek).not.toHaveBeenCalled();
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

  it('one calendar: no legend, and List or Month', async () => {
    const api = { getCalendarEvents: vi.fn().mockResolvedValue([EVENTS[0]]) };
    const built = calendarSheet(api, ['calendar.alex'], nameOf);
    const root = mount(built);
    await built.start();
    expect(root.querySelector('.hd-callegend')).toBeNull();
    expect([...root.querySelectorAll('.hd-win__chip')].map((c) => c.textContent)).toEqual(['List', 'Month']);
    expect(root.querySelector('.hd-win__row-level')).toBeNull();
  });

  it('one calendar on a phone: the list, and nothing over it', async () => {
    const api = { getCalendarEvents: vi.fn().mockResolvedValue([EVENTS[0]]) };
    const built = calendarSheet(api, ['calendar.alex'], nameOf, { sideBySide: false });
    const root = mount(built);
    await built.start();
    expect(root.querySelector('.hd-win__agenda-legend').hidden).toBe(true);
  });
});

describe('the month (#81)', () => {
  const monthEvents = [
    ...EVENTS,
    { summary: 'Cabin weekend', start: '2030-01-01', end: '2030-01-03', entity_id: 'calendar.house' },
  ];

  it('Month reads the whole month and draws it; a shared event is one bar', async () => {
    const { root } = await opened({ open: vi.fn() });
    chip(root, 'Month').click();
    expect(chip(root, 'Month').getAttribute('aria-pressed')).toBe('true');
    await vi.waitFor(() => expect(root.querySelector('.hd-calmonth')).not.toBeNull());
    const bars = [...root.querySelectorAll('.hd-calmonth__bar')];
    expect(bars.filter((b) => b.textContent.includes('Dinner'))).toHaveLength(1);
    const now = new Date();
    expect(root.querySelector('.hd-calmonth__title-month').textContent)
      .toBe(now.toLocaleDateString('en-US', { month: 'long', year: 'numeric' }));
  });

  it('asks for the month and a week either side, and again for the next month', async () => {
    const api = { getCalendarEvents: vi.fn().mockResolvedValue(monthEvents) };
    setCalendarMode('month');
    const built = calendarSheet(api, CALENDARS, nameOf, { open: vi.fn() });
    const root = mount(built);
    await built.start();
    const now = new Date();
    const [, start, end] = api.getCalendarEvents.mock.calls.at(-1);
    expect(start).toEqual(new Date(now.getFullYear(), now.getMonth(), 1 - 7));
    expect(end).toEqual(new Date(now.getFullYear(), now.getMonth() + 1, 1 + 7));
    root.querySelector('[aria-label="Next month"]').click();
    await vi.waitFor(() => expect(api.getCalendarEvents.mock.calls.at(-1)[1])
      .toEqual(new Date(now.getFullYear(), now.getMonth() + 1, 1 - 7)));
    // Away from this month, the way back.
    await vi.waitFor(() => expect(chip(root, 'This month')).toBeDefined());
    chip(root, 'This month').click();
    await vi.waitFor(() => expect(chip(root, 'This month')).toBeUndefined());
  });

  it('a day opens as its own sheet: its events, a row each, a shared one once', async () => {
    const open = vi.fn();
    setCalendarMode('month');
    const api = { getCalendarEvents: vi.fn().mockResolvedValue(EVENTS) };
    const built = calendarSheet(api, CALENDARS, nameOf, { open });
    const root = mount(built);
    await built.start();
    const today = root.querySelector('.hd-calmonth__day.is-today');
    expect(today.tagName).toBe('BUTTON');
    today.click();
    const day = open.mock.calls[0][0];
    expect(day.title).toBe('Today');
    const sheet = mount(day);
    expect(names(sheet)).toEqual(['Dentist', 'Offsite', 'Dinner']);
    expect([...sheet.querySelectorAll('.hd-win__row-level')].map((n) => n.textContent)).toEqual(['Alex', 'Sam', 'Alex, Sam']);
  });
});
