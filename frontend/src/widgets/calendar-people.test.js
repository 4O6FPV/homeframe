/**
 * The family calendar's legend and people side by side (#57): names with the
 * colors, a toggle a lane, a column a person, and what two people share drawn
 * once across them.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

import { familyView, loadFamilyView } from '../core/calendar-owners.js';
import { setLocale, t } from '../core/i18n.js';
import {
  FAMILY, calendarLanes, laneDays, laneEvents, laneLegend, lanesSideBySide, mergeShared, monthGrid, monthRange,
  monthWeeks, spanOf, styled, weekBars, weekStartDay,
} from './calendar-people.js';

const NOW = new Date(2026, 6, 15, 10, 30); // Wednesday, 10:30 here
const iso = (d, h, m = 0) => new Date(2026, 6, d, h, m).toISOString();

const ALEX = { id: 'person_alex', name: 'Alex', colour: '#112233', calendars: ['calendar.alex'] };
const SAM = { id: 'person_sam', name: 'Sam', colour: '#445566', calendars: ['calendar.sam'] };
const lanes = calendarLanes(['calendar.alex', 'calendar.sam', 'calendar.house'], [ALEX, SAM]);

const EVENTS = [
  { summary: 'Dentist', start: iso(15, 9), end: iso(15, 10), entity_id: 'calendar.alex' },
  { summary: 'Offsite', start: iso(15, 13), end: iso(15, 17), entity_id: 'calendar.sam' },
  { summary: 'Dinner', start: iso(15, 18), end: iso(15, 20), entity_id: 'calendar.alex' },
  { summary: 'Dinner', start: iso(15, 18), end: iso(15, 20), entity_id: 'calendar.sam' },
  { summary: 'Grandma visiting', start: '2026-07-15', end: '2026-07-17', entity_id: 'calendar.house' },
  { summary: 'Swim', start: iso(16, 16), end: iso(16, 17), entity_id: 'calendar.sam' },
  { summary: 'Next week', start: iso(22, 9), end: iso(22, 10), entity_id: 'calendar.alex' },
];

afterEach(() => { document.body.replaceChildren(); });

describe('a school or team feed (#129)', () => {
  it('nobody\'s and marked its own: a lane of its own name and color, never under Family', () => {
    const own = calendarLanes(['calendar.alex', 'calendar.house', 'calendar.school'], [ALEX], {
      nameOf: (id) => ({ 'calendar.school': 'Lincoln Elementary', 'calendar.house': 'House' }[id] ?? id),
      ownColour: (id) => (id === 'calendar.school' ? '#e8796b' : ''),
      ownLane: (id) => id === 'calendar.school',
    });
    expect(own.map((lane) => lane.name)).toEqual(['Alex', 'Family', 'Lincoln Elementary']);
    expect(own[2]).toMatchObject({ key: 'calendar.school', colour: '#e8796b', calendars: ['calendar.school'], feed: true });
    expect(own[1].calendars).toEqual(['calendar.house']);
  });

  it('a person\'s calendar is theirs, whatever it says', () => {
    const own = calendarLanes(['calendar.alex'], [ALEX], { ownLane: () => true });
    expect(own.map((lane) => lane.key)).toEqual(['person:person_alex']);
  });
});

describe('the legend', () => {
  it('names each lane beside its color, and is not drawn for one lane', () => {
    const legend = laneLegend(lanes, new Set(), vi.fn());
    expect(legend.getAttribute('role')).toBe('group');
    expect([...legend.querySelectorAll('.hd-callegend__name')].map((n) => n.textContent)).toEqual(['Alex', 'Sam', 'Family']);
    expect(legend.querySelector('.hd-callegend__dot').style.getPropertyValue('--lane-colour')).toBe('#112233');
    expect(laneLegend(lanes.slice(0, 1), new Set(), vi.fn())).toBeNull();
    expect(laneLegend([], new Set(), vi.fn())).toBeNull();
  });

  it('each name is a toggle that says whether it is showing, and a tap goes no further', () => {
    const onToggle = vi.fn();
    const outer = vi.fn();
    const legend = laneLegend(lanes, new Set(['calendar.sam']), onToggle);
    const wrap = document.createElement('div');
    wrap.addEventListener('click', outer);
    wrap.append(legend);
    document.body.append(wrap);
    const [alex, sam] = legend.querySelectorAll('button');
    expect(alex.getAttribute('aria-pressed')).toBe('true');
    expect(sam.getAttribute('aria-pressed')).toBe('false');
    expect(sam.classList.contains('is-off')).toBe(true);
    // The button's name is the person's name, not a color.
    expect(sam.textContent).toBe('Sam');
    sam.click();
    expect(onToggle).toHaveBeenCalledWith(lanes[1]);
    expect(outer).not.toHaveBeenCalled();
  });

  it('once somebody is filtered out, "Everyone" brings them all back', () => {
    const onAll = vi.fn();
    expect(laneLegend(lanes, new Set(), vi.fn(), onAll).querySelector('.is-all')).toBeNull();
    const legend = laneLegend(lanes, new Set(['calendar.sam']), vi.fn(), onAll);
    const everyone = legend.querySelector('.is-all');
    expect(everyone.textContent).toBe('Everyone');
    everyone.click();
    expect(onAll).toHaveBeenCalled();
  });

});

describe('an event\'s span', () => {
  it('reads a bare date as a whole local day, and an all-day event with no end as one day', () => {
    const one = spanOf({ start: '2026-07-15' });
    expect(one).toEqual({ start: new Date(2026, 6, 15), end: new Date(2026, 6, 16), allDay: true });
    const timed = spanOf({ start: { dateTime: iso(15, 9) }, end: { dateTime: iso(15, 10) } });
    expect(timed.allDay).toBe(false);
    expect(timed.end - timed.start).toBe(3600_000);
  });
});

describe('the days, side by side', () => {
  it('each event in its owner\'s column, a shared one across the top, an all-day one in the band of every day it covers', () => {
    const days = laneDays(laneEvents(EVENTS, lanes), lanes, new Set(), { now: NOW, days: 2 });
    expect(days.map((d) => d.day)).toEqual([new Date(2026, 6, 15), new Date(2026, 6, 16)]);
    const [today, tomorrow] = days;
    const titles = (list) => list.map((item) => item.raw.summary);
    expect(titles(today.cells.get('person:person_alex'))).toEqual(['Dentist']);
    expect(titles(today.cells.get('person:person_sam'))).toEqual(['Offsite']);
    expect(titles(today.shared)).toEqual(['Dinner']);
    // All day (#129): in the day's band, not in a column.
    expect(titles(today.allDay)).toEqual(['Grandma visiting']);
    expect(titles(tomorrow.allDay)).toEqual(['Grandma visiting']);
    expect(today.cells.get(FAMILY)).toEqual([]);
    expect(titles(tomorrow.cells.get('person:person_sam'))).toEqual(['Swim']);
    // Outside the days asked for: not drawn.
    expect(days.flatMap((d) => [...d.cells.values()].flat()).some((i) => i.raw.summary === 'Next week')).toBe(false);
  });

  it('a hidden person\'s events go, and an event they shared is then just the other\'s', () => {
    const [today] = laneDays(laneEvents(EVENTS, lanes), lanes, new Set(['calendar.alex']), { now: NOW, days: 1 });
    expect(today.cells.get('person:person_alex')).toEqual([]);
    expect(today.shared).toEqual([]);
    expect(today.cells.get('person:person_sam').map((i) => i.raw.summary)).toEqual(['Offsite', 'Dinner']);
  });
});

describe('the side-by-side view', () => {
  it('a column a lane showing, headed by its name; free when nothing is on', () => {
    const view = lanesSideBySide(laneEvents(EVENTS, lanes), lanes, new Set(['calendar.house']), { now: NOW, days: 2 });
    expect(view.style.getPropertyValue('--lanes')).toBe('2');
    expect([...view.querySelectorAll('.hd-calpeople__who')].map((n) => n.textContent)).toEqual(['Alex', 'Sam']);
    const [today, tomorrow] = view.querySelectorAll('.hd-calpeople__day');
    expect(today.querySelector('.hd-calpeople__day-title').textContent).toBe('Today');
    expect(today.classList.contains('is-today')).toBe(true);
    // The shared dinner is drawn once, naming both.
    const shared = today.querySelector('.hd-calpeople__shared');
    expect(shared.querySelectorAll('.hd-calpeople__event')).toHaveLength(1);
    expect(shared.textContent).toContain('Alex, Sam');
    expect([...today.querySelectorAll('.hd-calpeople__col')].map((c) => c.getAttribute('aria-label'))).toEqual(['Alex', 'Sam']);
    expect(tomorrow.querySelector('.hd-calpeople__day-title').textContent).toBe('Tomorrow');
    expect(tomorrow.querySelector('.hd-calpeople__col').textContent).toBe('Free');
  });

  it('an event says whose it is in its name, not only by its column\'s color', () => {
    const view = lanesSideBySide(laneEvents(EVENTS, lanes), lanes, new Set(), { now: NOW, days: 1 });
    const dentist = [...view.querySelectorAll('.hd-calpeople__event')].find((n) => n.textContent.includes('Dentist'));
    expect(dentist.getAttribute('aria-label')).toMatch(/^Dentist, .+, Alex$/);
  });

  it('opens an event only where the host says it can', () => {
    const onOpen = vi.fn((item) => item.raw.summary === 'Dentist');
    const view = lanesSideBySide(laneEvents(EVENTS, lanes), lanes, new Set(), { now: NOW, days: 1, onOpen });
    const buttons = [...view.querySelectorAll('button.hd-calpeople__event')];
    expect(buttons.map((b) => b.textContent.split(' ')[0])).toEqual(['Dentist']);
    buttons[0].click();
    expect(onOpen).toHaveBeenLastCalledWith(expect.objectContaining({ raw: EVENTS[0] }), false);
  });

  it('all day is a band at the top of each day, saying whose (#129)', () => {
    const view = lanesSideBySide(laneEvents(EVENTS, lanes), lanes, new Set(), { now: NOW, days: 2 });
    const [today] = view.querySelectorAll('.hd-calpeople__day');
    const band = today.querySelector('.hd-calpeople__allday');
    expect(band.getAttribute('aria-label')).toBe('All day');
    // Before the shared events and the columns: the first thing under the day's name.
    expect(today.children[1]).toBe(band);
    expect(band.textContent).toContain('Grandma visiting');
    expect(band.querySelector('.hd-calpeople__event').classList.contains('is-band')).toBe(true);
    expect(band.querySelector('.hd-calpeople__when').textContent).toBe('Family');
    // Named in the order it shows: what, whose, then all day.
    expect(band.querySelector('.hd-calpeople__event').getAttribute('aria-label')).toBe('Grandma visiting, Family, All day');
  });

  it('a repeating event carries the repeat mark, said in its name', () => {
    const repeating = [{ summary: 'Piano', start: iso(15, 16), end: iso(15, 17), entity_id: 'calendar.alex', rrule: 'FREQ=WEEKLY' }];
    const view = lanesSideBySide(laneEvents(repeating, lanes), lanes, new Set(), { now: NOW, days: 1 });
    const event = view.querySelector('.hd-calpeople__event');
    expect(event.querySelector('.hd-calpeople__repeat').getAttribute('aria-hidden')).toBe('true');
    expect(event.getAttribute('aria-label')).toMatch(/Repeats$/);
  });

  it('a day\'s meal under its name, and a person\'s shift as a light band in their column (#129)', () => {
    const view = lanesSideBySide(laneEvents(EVENTS, lanes), lanes, new Set(), {
      now: NOW,
      days: 1,
      dayLine: () => Object.assign(document.createElement('p'), { className: 'meal', textContent: 'Dinner: Tacos' }),
      laneNote: (lane) => (lane.key === 'person:person_sam' ? 'Nights' : ''),
    });
    const [today] = view.querySelectorAll('.hd-calpeople__day');
    expect(today.querySelector('.meal').textContent).toBe('Dinner: Tacos');
    const [alex, sam] = today.querySelectorAll('.hd-calpeople__col');
    expect(alex.querySelector('.hd-calpeople__shift')).toBeNull();
    expect(sam.firstElementChild.textContent).toBe('Nights');
  });

  it('with every lane hidden it says so, and how to bring them back', () => {
    const view = lanesSideBySide([], lanes, new Set(['calendar.alex', 'calendar.sam', 'calendar.house']), { now: NOW });
    expect(view.textContent).toBe('Every calendar is hidden: tap a name to show it');
  });
});

describe('a shared event in a list (#81)', () => {
  it('is one entry naming everyone whose it is, whichever way each calendar wrote its time', () => {
    const merged = mergeShared([
      { summary: 'Dinner', start: '2026-07-15T18:00:00-04:00', end: '2026-07-15T20:00:00-04:00', uid: 'x', entity_id: 'calendar.sam' },
      { summary: 'dinner ', start: '2026-07-15T22:00:00Z', end: '2026-07-16T00:00:00Z', uid: 'x', entity_id: 'calendar.alex' },
      { summary: 'Dentist', start: iso(15, 9), end: iso(15, 10), entity_id: 'calendar.alex' },
    ], lanes);
    expect(merged.map((e) => e.summary)).toEqual(['Dinner', 'Dentist']);
    // In the legend's order, and every calendar's own copy kept (an edit is aimed at one).
    expect(merged[0].hfLanes.map((l) => l.name)).toEqual(['Alex', 'Sam']);
    expect(merged[0].hfCopies.map((c) => c.entity_id)).toEqual(['calendar.sam', 'calendar.alex']);
  });

  it('two different events with the same title and time stay two (their uids differ)', () => {
    const merged = mergeShared([
      { summary: 'Practice', start: iso(15, 9), end: iso(15, 10), uid: 'a', entity_id: 'calendar.alex' },
      { summary: 'Practice', start: iso(15, 9), end: iso(15, 10), uid: 'b', entity_id: 'calendar.sam' },
    ], lanes);
    expect(merged).toHaveLength(2);
  });
});

describe('the month (#81)', () => {
  const july = new Date(2026, 6, 1);

  it('whole weeks from the one with the 1st to the one with the last day, starting where the language starts them', () => {
    expect(weekStartDay('xx-invalid-')).toBe(0);
    const sunday = monthWeeks(july, 0);
    expect(sunday).toHaveLength(5);
    expect(sunday[0][0]).toEqual(new Date(2026, 5, 28));
    expect(sunday.at(-1)[6]).toEqual(new Date(2026, 7, 1));
    const monday = monthWeeks(july, 1);
    expect(monday[0][0]).toEqual(new Date(2026, 5, 29));
    expect(monthRange(july, 0)).toEqual({ start: new Date(2026, 5, 28), end: new Date(2026, 7, 2) });
  });

  it('a week\'s bars: the longest first in the first free row, a shared event once, cut at the week\'s edge', () => {
    const week = monthWeeks(july, 0)[2]; // 12-18 July
    const bars = weekBars(laneEvents(EVENTS, lanes), week);
    const at = (summary) => bars.find((b) => b.raw.summary === summary);
    expect(at('Grandma visiting')).toMatchObject({ from: 3, to: 4, slot: 0, before: false, after: false });
    expect(at('Dentist')).toMatchObject({ from: 3, to: 3, slot: 1 });
    expect(at('Dinner').lanes.map((l) => l.name)).toEqual(['Alex', 'Sam']);
    expect(bars.filter((b) => b.raw.summary === 'Dinner')).toHaveLength(1);
    // Swim, on Thursday: the first row free that day (Grandma's is not; Dentist's, on Wednesday, is).
    expect(at('Swim')).toMatchObject({ from: 4, slot: 1 });
    const long = weekBars(laneEvents([{ summary: 'Trip', start: '2026-07-17', end: '2026-07-21', entity_id: 'calendar.alex' }], lanes), week);
    expect(long[0]).toMatchObject({ from: 5, to: 6, before: false, after: true });
  });

  it('a timed event of a day or more is a bar across its days; a late one past midnight stays on its evening', () => {
    const week = monthWeeks(july, 0)[2];
    const late = weekBars(laneEvents([{ summary: 'Night shift', start: iso(15, 22), end: iso(16, 6), entity_id: 'calendar.sam' }], lanes), week);
    expect(late[0]).toMatchObject({ from: 3, to: 3 });
    const trip = weekBars(laneEvents([{ summary: 'Conference', start: iso(15, 9), end: iso(17, 0), entity_id: 'calendar.sam' }], lanes), week);
    // Ending at midnight, it ends the day before.
    expect(trip[0]).toMatchObject({ from: 3, to: 4 });
  });

  it('a hidden person\'s events leave the month; a shared one keeps the other\'s color', () => {
    const grid = monthGrid(laneEvents(EVENTS, lanes), lanes, new Set(['calendar.alex']), { month: july, now: NOW, firstDay: 0 });
    const titles = [...grid.querySelectorAll('.hd-calmonth__title')].map((n) => n.textContent);
    expect(titles).not.toContain('Dentist');
    const dinner = [...grid.querySelectorAll('.hd-calmonth__bar')].find((b) => b.textContent.includes('Dinner'));
    expect(dinner.classList.contains('is-shared')).toBe(false);
    expect(dinner.style.getPropertyValue('--lane-colour')).toBe('#445566');
  });

  it('without a way to open a day, the days are groups that still say what is on them', () => {
    const grid = monthGrid(laneEvents(EVENTS, lanes), lanes, new Set(), { month: july, now: NOW, firstDay: 0 });
    expect(grid.querySelector('button')).toBeNull();
    const today = grid.querySelector('.hd-calmonth__day.is-today');
    expect(today.getAttribute('role')).toBe('group');
    expect(today.getAttribute('aria-label')).toContain('Dinner, 6:00 PM – 8:00 PM, Alex, Sam');
  });
});

describe('fetched when first shown (NFR-2)', () => {
  it('links its own stylesheet once, and is ready once the sheet has loaded', async () => {
    const ready = styled();
    const link = document.head.querySelector('link[data-hf-calpeople]');
    expect(link.rel).toBe('stylesheet');
    link.dispatchEvent(new Event('load'));
    await ready;
    await styled();
    expect(document.head.querySelectorAll('link[data-hf-calpeople]')).toHaveLength(1);
  });

  it('is not there until asked for, then is the module', async () => {
    expect(familyView()).toBeNull();
    const module = await loadFamilyView();
    expect(familyView()).toBe(module);
    expect(module.lanesSideBySide).toBe(lanesSideBySide);
  });
});

describe('its words', () => {
  afterEach(async () => { await setLocale('en-US'); });

  it('come with it, in the language the screen speaks', async () => {
    expect(t('calendar.family')).toBe('Family');
    await setLocale('ar');
    await styled();
    expect(t('calendar.family')).toBe('العائلة');
  });
});
