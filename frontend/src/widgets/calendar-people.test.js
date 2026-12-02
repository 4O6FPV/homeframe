/**
 * The family calendar's legend and people side by side (#57): names with the
 * colors, a toggle a lane, a column a person, and what two people share drawn
 * once across them.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

import { familyView, loadFamilyView } from '../core/calendar-owners.js';
import { setLocale, t } from '../core/i18n.js';
import {
  FAMILY, calendarLanes, laneDays, laneEvents, laneLegend, lanesSideBySide, spanOf, styled,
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
  it('each event in its owner\'s column, a shared one across the top, an all-day one on every day it covers', () => {
    const days = laneDays(laneEvents(EVENTS, lanes), lanes, new Set(), { now: NOW, days: 2 });
    expect(days.map((d) => d.day)).toEqual([new Date(2026, 6, 15), new Date(2026, 6, 16)]);
    const [today, tomorrow] = days;
    const titles = (list) => list.map((item) => item.raw.summary);
    expect(titles(today.cells.get('person:person_alex'))).toEqual(['Dentist']);
    expect(titles(today.cells.get('person:person_sam'))).toEqual(['Offsite']);
    expect(titles(today.shared)).toEqual(['Dinner']);
    expect(titles(today.cells.get(FAMILY))).toEqual(['Grandma visiting']);
    expect(titles(tomorrow.cells.get(FAMILY))).toEqual(['Grandma visiting']);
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

  it('with every lane hidden it says so, and how to bring them back', () => {
    const view = lanesSideBySide([], lanes, new Set(['calendar.alex', 'calendar.sam', 'calendar.house']), { now: NOW });
    expect(view.textContent).toBe('Every calendar is hidden: tap a name to show it');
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
