/**
 * The calendar — FR-W-7.
 *
 * §5.2b calls this "a flagship widget with real design effort", and what makes
 * a wall calendar readable is mostly arithmetic: which window to fetch, which
 * day an event belongs to, where the 1st lands under the weekday header, and
 * whether an all-day event sorts above a 9am meeting. None of that was covered.
 *
 * Dates are pinned with fake timers rather than mocked, because every one of
 * these functions is *about* dates and a stubbed `Date` would test the stub.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setResting } from '../core/rest.js';
import { _resetPeople, loadPeople } from '../core/people.js';
import { _resetCalendarView } from './calendar-people.js';

// The side-by-side view's stylesheet never loads in jsdom: ready at once here.
vi.mock('./calendar-people.js', async (original) => ({ ...(await original()), styled: () => Promise.resolve() }));
import calendarWidget, {
  colourFor,
  groupByDay,
  normaliseEvent,
  rangeFor,
  _showEventDetail as showEventDetail,
} from './calendar.js';

// A Wednesday, deliberately: `rangeFor('week')` walks back to Sunday, and a
// Monday or a Sunday would let an off-by-one through unnoticed.
const NOW = new Date('2026-07-15T10:30:00');

const event = (overrides = {}) => ({
  summary: 'Standup',
  start: '2026-07-15T09:00:00',
  end: '2026-07-15T09:15:00',
  entity_id: 'calendar.work',
  ...overrides,
});

function makeCtx(events = [], overrides = {}) {
  return {
    config: { entities: ['calendar.work'], view: 'agenda' },
    state: null,
    states: {},
    actions: {},
    callService: vi.fn(),
    api: { getCalendarEvents: vi.fn().mockResolvedValue(events) },
    ...overrides,
  };
}

/** Render and let the initial fetch settle.
 *
 * Waits on the placeholder rows, NOT on the word "Loading". The card used to
 * print that word and this helper waited for it to go; when the loading state
 * became skeleton rows instead, the condition was instantly true and every one
 * of these tests began asserting against a card that had not fetched yet. A
 * wait that cannot fail is worse than no wait, because it looks like one. */
async function render(ctx) {
  const root = calendarWidget.render(ctx);
  document.body.append(root);
  await vi.waitFor(() => {
    if (root.querySelector('.hd-cal__day--waiting')) throw new Error('still loading');
  });
  return root;
}

beforeEach(() => {
  document.body.replaceChildren();
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(NOW);
});

afterEach(() => {
  // The rest flag is module state shared with the real screensaver; a test
  // that left it set would put every later loader test to sleep.
  setResting(false);
  vi.useRealTimers();
});

describe('the fetch window', () => {
  it('asks for the configured number of days ahead in agenda view', () => {
    const { start, end } = rangeFor('agenda', NOW, 7);
    expect(new Date(start).getDate()).toBe(15);
    expect(new Date(start).getHours()).toBe(0);
    expect(new Date(end).getDate()).toBe(22);
  });

  it('asks for exactly one day in day view', () => {
    const { start, end } = rangeFor('day', NOW, 7);
    expect(new Date(end) - new Date(start)).toBe(86400000);
  });

  it('starts a week on the Sunday before, not on the day you asked', () => {
    const { start, end } = rangeFor('week', NOW, 7);
    // 15 July 2026 is a Wednesday; the week begins on the 12th.
    expect(new Date(start).getDate()).toBe(12);
    expect(new Date(start).getDay()).toBe(0);
    expect(new Date(end).getDate()).toBe(19);
  });

  it('covers a whole calendar month in month view, and a week either side for its first and last weeks', () => {
    const { start, end } = rangeFor('month', NOW, 7);
    expect(new Date(start)).toEqual(new Date(2026, 5, 24));
    expect(new Date(end)).toEqual(new Date(2026, 7, 8));
  });

  it('never asks for a zero-length window', () => {
    // `days: 0` from a hand-edited dashboard would otherwise fetch nothing and
    // render "Nothing scheduled" for a full calendar.
    const { start, end } = rangeFor('agenda', NOW, 0);
    expect(new Date(end) - new Date(start)).toBeGreaterThan(0);
  });
});

describe('normalising an event', () => {
  it('reads a date-only start as all-day', () => {
    // This distinction drives the entire layout: HA sends a date for an all-day
    // event and a datetime for a timed one, and nothing else marks the type.
    const normalised = normaliseEvent(event({ start: '2026-07-15', end: '2026-07-16' }));
    expect(normalised.allDay).toBe(true);
    expect(normalised.start.getHours()).toBe(0);
  });

  it('reads a datetime start as timed', () => {
    expect(normaliseEvent(event()).allDay).toBe(false);
  });

  it('keeps a change still waiting for Google or Microsoft (#239)', () => {
    expect(normaliseEvent(event({ waiting: true })).waiting).toBe(true);
    expect(normaliseEvent(event()).waiting).toBe(false);
  });

  it('accepts the `start_time` spelling too', () => {
    const normalised = normaliseEvent({ start_time: '2026-07-15T09:00:00', summary: 'x' });
    expect(normalised.valid).toBe(true);
    expect(normalised.start.getHours()).toBe(9);
  });

  it('falls back to a placeholder title rather than rendering "undefined"', () => {
    expect(normaliseEvent({ start: '2026-07-15' }).summary).toBe('(no title)');
  });

  it('marks an unparseable event invalid instead of rendering an Invalid Date', () => {
    expect(normaliseEvent({ start: 'not a date' }).valid).toBe(false);
    expect(normaliseEvent({}).valid).toBe(false);
  });

  it('survives an all-day event with no end', () => {
    const normalised = normaliseEvent({ start: '2026-07-15', summary: 'Holiday' });
    expect(normalised.valid).toBe(true);
    expect(normalised.end.getTime()).toBe(normalised.start.getTime());
  });
});

describe('grouping', () => {
  it('puts all-day events above timed ones within a day', () => {
    // The order a person scans: what is true all day, then what happens when.
    const groups = groupByDay([
      event({ summary: 'Standup', start: '2026-07-15T09:00:00' }),
      event({ summary: 'Holiday', start: '2026-07-15', end: '2026-07-16' }),
      event({ summary: 'Review', start: '2026-07-15T14:00:00' }),
    ]);
    const [day] = [...groups.values()];
    expect(day.map((entry) => entry.summary)).toEqual(['Holiday', 'Standup', 'Review']);
  });

  it('an all-day event of several days is at the top of each of them (#129)', () => {
    const groups = groupByDay([
      event({ summary: 'Standup', start: '2026-07-16T09:00:00' }),
      event({ summary: 'Camp', start: '2026-07-15', end: '2026-07-18' }),
    ]);
    expect([...groups.keys()].map((key) => new Date(key).getDate())).toEqual([15, 16, 17]);
    expect([...groups.values()].map((day) => day[0].summary)).toEqual(['Camp', 'Camp', 'Camp']);
    expect(groups.get(new Date(2026, 6, 16).toDateString()).map((entry) => entry.summary)).toEqual(['Camp', 'Standup']);
  });

  it('orders the days chronologically whatever order they arrived in', () => {
    const groups = groupByDay([
      event({ start: '2026-07-17T09:00:00' }),
      event({ start: '2026-07-15T09:00:00' }),
      event({ start: '2026-07-16T09:00:00' }),
    ]);
    expect([...groups.keys()].map((key) => new Date(key).getDate())).toEqual([15, 16, 17]);
  });

  it('drops unparseable events rather than grouping them under Invalid Date', () => {
    const groups = groupByDay([event(), { start: 'nonsense' }, {}]);
    expect(groups.size).toBe(1);
  });

  it('groups an empty list into nothing', () => {
    expect(groupByDay([]).size).toBe(0);
  });
});

describe('colour', () => {
  it('gives a calendar the same colour every time', () => {
    // No configuration, and stable across restarts — a calendar that changes
    // color when the panel reboots is worse than one color for everything.
    expect(colourFor('calendar.work')).toBe(colourFor('calendar.work'));
  });

  it('separates two calendars', () => {
    expect(colourFor('calendar.work')).not.toBe(colourFor('calendar.family'));
  });

  it('returns a colour for an event with no entity id', () => {
    expect(colourFor('')).toMatch(/^#[0-9a-f]{6}$/i);
  });
});

describe('the agenda', () => {
  it('heads today as "Today" rather than as a date', () => {
    return render(makeCtx([event()])).then((root) => {
      expect(root.querySelector('.hd-cal__day-title').textContent).toBe('Today');
      expect(root.querySelector('.hd-cal__day').classList.contains('is-today')).toBe(true);
    });
  });

  it('heads tomorrow as "Tomorrow"', async () => {
    const root = await render(makeCtx([event({ start: '2026-07-16T09:00:00' })]));
    expect(root.querySelector('.hd-cal__day-title').textContent).toBe('Tomorrow');
  });

  it('names a day further out', async () => {
    const root = await render(makeCtx([event({ start: '2026-07-20T09:00:00' })]));
    const heading = root.querySelector('.hd-cal__day-title').textContent;
    expect(heading).toContain('Jul');
    expect(heading).toContain('20');
  });

  it('says "All day" instead of a time, and marks the row', async () => {
    const root = await render(
      makeCtx([event({ start: '2026-07-15', end: '2026-07-16', summary: 'Holiday' })]),
    );
    const row = root.querySelector('.hd-cal__event');
    expect(row.classList.contains('is-allday')).toBe(true);
    expect(row.querySelector('.hd-cal__event-when').textContent).toBe('All day');
  });

  it('puts what is happening above when it is happening', async () => {
    // The artifact's `.calev`: rail, title, then the clock underneath. Ours led
    // with a 5em time column, so the first thing on every line was a number and
    // the column of numbers was what the eye landed on.
    const root = await render(makeCtx([event({ summary: 'Standup' })]));
    const row = root.querySelector('.hd-cal__event');
    const parts = [...row.children].map((n) => n.className);
    expect(parts).toEqual(['hd-cal__event-rail', 'hd-cal__event-main']);
    const main = [...row.querySelector('.hd-cal__event-main').children];
    expect(main[0].textContent).toBe('Standup');
    expect(main[1].className).toBe('hd-cal__event-when');
  });

  it('puts the location after the time on the one line they share', async () => {
    const withLocation = await render(makeCtx([event({ location: 'Room 2' })]));
    expect(withLocation.querySelector('.hd-cal__event-when').textContent).toContain('Room 2');

    document.body.replaceChildren();
    const without = await render(makeCtx([event()]));
    expect(without.querySelector('.hd-cal__event-when').textContent).not.toContain('·');
  });

  it('says how many are on today, on the header line', async () => {
    /* "4 today" is the artifact's state line, and the card was refusing to give
     * it: the header's value slot was set to the empty string, so a card whose
     * whole subject is what is on said nothing about how much of it there was.
     * You had to count the rows — and the rows are what gets shed when the card
     * is short, so on a small card it was uncountable as well as unstated. */
    const root = await render(makeCtx([
      event({ start: '2026-07-15T09:00:00', summary: 'Standup' }),
      event({ start: '2026-07-15T14:30:00', summary: 'Sam working' }),
      // Tomorrow: on the card, not in the count.
      event({ start: '2026-07-16T09:00:00', summary: 'Later' }),
    ]));
    expect(root.querySelector('.hd-tile__value').textContent).toBe('2 today');
  });

  it('says "Nothing today" rather than "0 today"', async () => {
    const root = await render(makeCtx([event({ start: '2026-07-16T09:00:00' })]));
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Nothing today');
  });

  it('says so when there is nothing scheduled', async () => {
    const root = await render(makeCtx([]));
    expect(root.textContent).toContain('Nothing scheduled');
  });

  it('says an empty week once: the body line speaks and the state line stands down', async () => {
    // "Nothing today" over "Nothing scheduled" was one fact said twice (the
    // gallery's Calendar card). One quiet line, at the foot.
    const root = await render(makeCtx([]));
    expect(root.querySelector('.hd-tile__value').textContent).toBe('');
    expect(root.querySelectorAll('.hd-cal__empty')).toHaveLength(1);
  });

  it('an event row is reachable from the keyboard', async () => {
    const root = await render(makeCtx([event({ start: '2026-07-15T09:00:00', summary: 'Dentist' })]));
    const row = root.querySelector('.hd-cal__event');
    expect(row.getAttribute('role')).toBe('button');
    expect(row.getAttribute('tabindex')).toBe('0');
    row.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    expect(document.querySelector('.hd-cal__detail')).not.toBeNull();
  });

  it('says the calendar is unavailable rather than claiming the day is clear', async () => {
    /* Found by e2e/flash-detector.mjs clicking around the kitchen: the request
     * answers 502 — "Service call requested response data but did not match any
     * entities" — because every Google calendar in this house is currently
     * `unavailable`, and Home Assistant will not return events for those. The
     * card read "Nothing scheduled" throughout: a free afternoon, confidently,
     * on a day that may be full.
     *
     * The error was already being captured and then dropped. A widget that
     * cannot reach its data has to say so, or it is lying rather than
     * degrading. */
    const root = await render(makeCtx([], {
      api: {
        getCalendarEvents: vi.fn().mockRejectedValue(
          new Error('home_assistant_error: Service call requested response data'),
        ),
      },
    }));
    expect(root.textContent).toContain('Calendar unavailable');
    expect(root.textContent).not.toContain('Nothing scheduled');
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Unavailable');
  });

  it('says so when no calendars are configured, rather than fetching nothing', async () => {
    const ctx = makeCtx([], { config: { entities: [] } });
    const root = await render(ctx);
    expect(root.textContent).toContain('No calendars selected');
    expect(ctx.api.getCalendarEvents).not.toHaveBeenCalled();
  });

  it('surfaces a fetch failure rather than an empty calendar', async () => {
    /* The intent is unchanged — a card that cannot reach its data must not
     * claim the day is clear. What changed is the wording: it used to print the
     * raw error, which on the kitchen wall read "502 Bad Gateway" under a face
     * saying "Nothing today". Nobody standing in a kitchen can act on a status
     * code; they can act on "the calendar is unreachable". */
    const root = await render(makeCtx([], {
      api: { getCalendarEvents: vi.fn().mockRejectedValue(new Error('HA unreachable')) },
    }));
    expect(root.textContent).not.toContain('Nothing scheduled');
    expect(root.textContent).toContain('Calendar unavailable');
    // And the real message is still there for whoever is debugging.
    expect(root.querySelector('.hd-cal__empty--error').getAttribute('title'))
      .toContain('HA unreachable');
  });
});

describe('the month (#81)', () => {
  const monthCtx = (events = [], entities = ['calendar.work']) =>
    makeCtx(events, { config: { entities, view: 'month' } });
  const days = (root) => [...root.querySelectorAll('.hd-calmonth__day')];
  const num = (cell) => cell.querySelector('.hd-calmonth__num').textContent;

  it('whole weeks: the 1st under its weekday, the days either side of the month quieter', async () => {
    // 1 July 2026 is a Wednesday: the first week starts on Sunday 28 June.
    const root = await render(monthCtx());
    const cells = days(root);
    expect(cells).toHaveLength(35);
    expect(num(cells[0])).toBe('28');
    expect(cells[0].classList.contains('is-out')).toBe(true);
    expect(num(cells[3])).toBe('1');
    expect(cells[3].classList.contains('is-out')).toBe(false);
    expect(num(cells.at(-1))).toBe('1');
  });

  it('marks today, for the eye and for a screen reader', async () => {
    const root = await render(monthCtx());
    const today = root.querySelectorAll('.hd-calmonth__day.is-today');
    expect(today).toHaveLength(1);
    expect(num(today[0])).toBe('15');
    expect(today[0].getAttribute('aria-current')).toBe('date');
  });

  it('an event of several days is one bar across them', async () => {
    const root = await render(monthCtx([event({ start: '2026-07-15', end: '2026-07-18', summary: 'Camp' })]));
    const bars = [...root.querySelectorAll('.hd-calmonth__bar')];
    expect(bars).toHaveLength(1);
    expect(bars[0].textContent).toBe('Camp');
    expect(bars[0].classList.contains('is-long')).toBe(true);
    // Wednesday to Friday: the week's fourth column, three wide.
    expect(bars[0].style.gridColumn).toBe('4 / span 3');
  });

  it('a bar that runs past the end of a week carries on in the next, squared where it is cut', async () => {
    const root = await render(monthCtx([event({ start: '2026-07-17', end: '2026-07-21', summary: 'Long weekend' })]));
    const [friday, monday] = root.querySelectorAll('.hd-calmonth__bar');
    expect(friday.classList.contains('goes-on')).toBe(true);
    expect(friday.style.gridColumn).toBe('6 / span 2');
    expect(monday.classList.contains('goes-back')).toBe(true);
    expect(monday.style.gridColumn).toBe('1 / span 2');
  });

  it('a timed event says its time; a day with more than fits says how many more', async () => {
    const root = await render(monthCtx(Array.from({ length: 8 }, (_, index) =>
      event({ start: `2026-07-15T0${index}:00:00`, end: `2026-07-15T0${index}:30:00`, summary: `E${index}` }))));
    const today = root.querySelector('.hd-calmonth__day.is-today');
    // Three bars before the tile is laid out (jsdom has no layout), "+5" for the rest.
    expect(root.querySelectorAll('.hd-calmonth__bar')).toHaveLength(3);
    expect(root.querySelector('.hd-calmonth__bar .hd-calmonth__time').textContent).toBe('12:00 AM');
    expect(today.querySelector('.hd-calmonth__more').textContent).toBe('+5');
    // Every one of them is said, though, not only drawn.
    expect(today.querySelector('.hd-calmonth__said').textContent).toMatch(/^Wednesday, July 15: 8 events; E0/);
    // Named by what it shows first (WCAG 2.5.3), then in words.
    expect(today.hasAttribute('aria-label')).toBe(false);
    expect(today.textContent).toMatch(/^15\+5Wednesday/);
  });

  it('an event two people share is one bar, in both their colors and with both their initials', async () => {
    _resetPeople();
    await loadPeople(async () => ({
      ok: true,
      json: async () => ({ people: [
        { id: 'a', name: 'Alex', colour: '#112233', calendars: ['calendar.alex'] },
        { id: 's', name: 'Sam', colour: '#445566', calendars: ['calendar.sam'] },
      ] }),
    }));
    const dinner = { summary: 'Dinner', start: '2026-07-16T18:00:00-04:00', end: '2026-07-16T20:00:00-04:00' };
    const root = await render(monthCtx([
      { ...dinner, entity_id: 'calendar.alex' },
      // The same dinner, written in UTC by the other calendar.
      { ...dinner, start: '2026-07-16T22:00:00Z', end: '2026-07-17T00:00:00Z', entity_id: 'calendar.sam' },
    ], ['calendar.alex', 'calendar.sam']));
    const bars = root.querySelectorAll('.hd-calmonth__bar');
    expect(bars).toHaveLength(1);
    expect(bars[0].classList.contains('is-shared')).toBe(true);
    expect(bars[0].querySelectorAll('.hd-calmonth__edge > span')).toHaveLength(2);
    expect(bars[0].querySelector('.hd-calmonth__who').textContent).toBe('AS');
    _resetPeople();
  });

  it('a day is the button, not a bar: it opens that day, and an event opens from there', async () => {
    const root = await render(monthCtx([event()]));
    expect(root.querySelector('.hd-calmonth__bar').getAttribute('aria-hidden')).toBe('true');
    root.querySelector('.hd-calmonth__day.is-today').click();
    const dialog = document.querySelector('.hd-cal__detail');
    expect(dialog.querySelector('.hd-cal__detail-title').textContent).toBe('Today');
    dialog.querySelector('.hd-cal__event').click();
    expect(document.querySelectorAll('.hd-overlay')).toHaveLength(1);
    expect(document.querySelector('.hd-cal__detail-title').textContent).toBe('Standup');
  });
});

describe('a shared event in the agenda (#81)', () => {
  it('is one row naming both people, a rail in each one\'s color', async () => {
    _resetPeople();
    await loadPeople(async () => ({
      ok: true,
      json: async () => ({ people: [
        { id: 'a', name: 'Alex', colour: '#112233', calendars: ['calendar.alex'] },
        { id: 's', name: 'Sam', colour: '#445566', calendars: ['calendar.sam'] },
      ] }),
    }));
    const root = await render(makeCtx([
      event({ entity_id: 'calendar.alex', summary: 'Dinner' }),
      event({ entity_id: 'calendar.sam', summary: 'Dinner' }),
    ], { config: { entities: ['calendar.alex', 'calendar.sam'], view: 'agenda' } }));
    const rows = root.querySelectorAll('.hd-cal__event');
    expect(rows).toHaveLength(1);
    expect(rows[0].querySelectorAll('.hd-cal__event-rail')).toHaveLength(2);
    expect(rows[0].getAttribute('aria-label')).toContain('Alex, Sam');
    // Counted once.
    expect(root.querySelector('.hd-tile__value').textContent).toBe('1 today');
    _resetPeople();
  });
});

describe('the view switcher', () => {
  /* Off the face by default — the artifact's calendar card has none, and four
   * buttons across the top of a desk card were taller than the single event
   * they left room for. A board can still ask for them. */
  const withSwitcher = (events, extra = {}) => makeCtx(events, {
    ...extra,
    config: { entities: ['calendar.work'], show_view_switcher: true, ...(extra.config ?? {}) },
  });

  it('is not on the face unless the board asks for it', async () => {
    const root = await render(makeCtx([event()]));
    expect(root.querySelector('.hd-cal__switcher')).toBeNull();
  });

  it('offers every view and marks the current one', async () => {
    const root = await render(withSwitcher([event()]));
    const views = [...root.querySelectorAll('.hd-cal__view')].map((b) => b.textContent);
    expect(views).toEqual(['agenda', 'day', 'week', 'month', 'people']);

    const current = root.querySelector('.hd-cal__view.is-current');
    expect(current.textContent).toBe('agenda');
    expect(current.getAttribute('aria-pressed')).toBe('true');
  });

  it('refetches with the new range when the view changes', async () => {
    const ctx = withSwitcher([event()]);
    const root = await render(ctx);
    ctx.api.getCalendarEvents.mockClear();

    [...root.querySelectorAll('.hd-cal__view')]
      .find((button) => button.textContent === 'month')
      .click();

    await vi.waitFor(() => {
      if (!ctx.api.getCalendarEvents.mock.calls.length) throw new Error('not yet');
    });
    // A month view showing a week of events would be a calendar that lies
    // about how busy the month is.
    const [, start, end] = ctx.api.getCalendarEvents.mock.calls[0];
    expect(new Date(start) <= new Date(2026, 6, 1)).toBe(true);
    expect(new Date(end) >= new Date(2026, 7, 1)).toBe(true);
  });

  it('can be turned off explicitly too', async () => {
    const root = await render(makeCtx([event()], {
      config: { entities: ['calendar.work'], show_view_switcher: false },
    }));
    expect(root.querySelector('.hd-cal__switcher')).toBeNull();
  });
});

describe('event detail', () => {
  const detail = () => document.querySelector('.hd-cal__detail');

  it('opens on tapping an event', async () => {
    const root = await render(makeCtx([event({ location: 'Room 2', description: 'Notes' })]));
    root.querySelector('.hd-cal__event').click();

    expect(detail().textContent).toContain('Standup');
    expect(detail().textContent).toContain('Room 2');
    expect(detail().textContent).toContain('Notes');
  });

  it('renders a description as text, never as markup (FR-SEC-6)', async () => {
    const root = await render(
      makeCtx([event({ description: '<img src=x onerror="window.__pwned = 1">' })]),
    );
    root.querySelector('.hd-cal__event').click();

    expect(detail().querySelector('img')).toBeNull();
    expect(detail().textContent).toContain('<img');
  });

  it('closes on the button, the backdrop and Escape', async () => {
    const root = await render(makeCtx([event()]));

    root.querySelector('.hd-cal__event').click();
    detail().querySelector('.hd-btn').click();
    expect(detail()).toBeNull();

    root.querySelector('.hd-cal__event').click();
    document.querySelector('.hd-overlay').click();
    expect(detail()).toBeNull();

    root.querySelector('.hd-cal__event').click();
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    expect(detail()).toBeNull();
  });

  it('does not leave a key listener behind when closed by tap', async () => {
    // Detaching only on Escape leaked a document listener every time an event
    // was opened and dismissed with a finger — which, on a wall panel, is
    // every time.
    const added = vi.spyOn(document, 'addEventListener');
    const removed = vi.spyOn(document, 'removeEventListener');

    const root = await render(makeCtx([event()]));
    for (let index = 0; index < 3; index += 1) {
      root.querySelector('.hd-cal__event').click();
      detail().querySelector('.hd-btn').click();
    }

    const keydownAdds = added.mock.calls.filter(([type]) => type === 'keydown').length;
    const keydownRemoves = removed.mock.calls.filter(([type]) => type === 'keydown').length;
    expect(keydownRemoves).toBe(keydownAdds);

    added.mockRestore();
    removed.mockRestore();
  });


  it('shows a whole-day event as "All day" rather than midnight to midnight', () => {
    showEventDetail(
      normaliseEvent(event({ start: '2026-07-15', end: '2026-07-16', summary: 'Holiday' })),
    );
    expect(detail().textContent).toContain('All day');
    expect(detail().textContent).not.toContain('12:00 AM – 12:00 AM');
  });
});

describe('lifecycle', () => {
  it('stops refreshing once destroyed', async () => {
    const ctx = makeCtx([event()]);
    const root = await render(ctx);
    root._destroy();
    ctx.api.getCalendarEvents.mockClear();

    // The refresh is every five minutes; a tile removed from the page must not
    // keep asking HA for events forever.
    await vi.advanceTimersByTimeAsync(11 * 60 * 1000);
    expect(ctx.api.getCalendarEvents).not.toHaveBeenCalled();
  });

  it('titles itself from the config, and does not read as unavailable', async () => {
    const root = await render(makeCtx([event()], {
      config: { entities: ['calendar.work'], name: 'Family' },
    }));
    expect(root.querySelector('.hd-tile__name').textContent).toBe('Family');
    // A calendar has no single entity, so the tile's availability semantics do
    // not apply — without this it renders as a broken entity.
    expect(root.classList.contains('is-unavailable')).toBe(false);
  });
});

describe('a hidden switcher leaves no trace', () => {
  it('does not render the word "null" where the switcher was', async () => {
    // `replaceChildren(null, …)` stringifies the null into a text node — the
    // desk's "Next up" card said "null" above TODAY.
    const root = await render(makeCtx([event()], {
      config: { entities: ['calendar.work'], view: 'agenda', show_view_switcher: false },
    }));
    expect(root.querySelector('.hd-cal__switcher')).toBeNull();
    expect(root.querySelector('.hd-cal').textContent).not.toContain('null');
  });
});

describe('arriving before the events have loaded', () => {
  it('holds the agenda open with placeholder rows, not a Loading line', () => {
    // A single line of text where a week of rows is about to be is a hole the
    // card then fills — and a hole that fills is what a person sees as the
    // screen jumping. Measured on the glass elsewhere on this panel: a page
    // that arrives empty and completes later shows three distinct pictures
    // where a clean arrival shows two.
    const root = calendarWidget.render(makeCtx());
    document.body.append(root);

    expect(root.textContent).not.toMatch(/Loading/i);
    const waiting = root.querySelectorAll('.hd-cal__day--waiting');
    expect(waiting.length).toBeGreaterThan(1);
    // Furniture, not content: nothing here should be read out or reachable.
    expect(root.querySelector('.hd-cal__agenda').getAttribute('aria-hidden')).toBe('true');
  });
});

describe('resting with the panel (core/rest.js)', () => {
  it('skips its refresh behind the screensaver, then refreshes once on wake', async () => {
    const ctx = makeCtx([event()]);
    await render(ctx);
    const before = ctx.api.getCalendarEvents.mock.calls.length;

    // The saver takes the glass: three whole refresh windows pass and the
    // card fetches nothing — this used to poll every five minutes, all
    // night, into a black layer.
    setResting(true);
    await vi.advanceTimersByTimeAsync(3 * 5 * 60 * 1000);
    expect(ctx.api.getCalendarEvents.mock.calls.length).toBe(before);

    // The first glance after waking sees a current card: one repaid tick,
    // immediately, not a queue of missed ones.
    setResting(false);
    expect(ctx.api.getCalendarEvents.mock.calls.length).toBe(before + 1);
    await vi.advanceTimersByTimeAsync(0);
  });
});

describe('the family calendar (#57)', () => {
  const ALEX = { id: 'person_alex', entity_id: 'person.alex', name: 'Alex', colour: '#112233', calendars: ['calendar.alex'] };
  // Kept by Homeframe alone: no entity id (a house without Home Assistant).
  const SAM = { id: 'local_sam', entity_id: '', name: 'Sam', colour: '#445566', calendars: ['calendar.sam'], local: true };
  const EVENTS = [
    event({ summary: 'Dentist', start: '2026-07-15T13:00:00', end: '2026-07-15T14:00:00', entity_id: 'calendar.alex' }),
    event({ summary: 'Offsite', start: '2026-07-15T15:00:00', end: '2026-07-15T17:00:00', entity_id: 'calendar.sam' }),
    event({ summary: 'Bins out', start: '2026-07-15', end: '2026-07-16', entity_id: 'calendar.house' }),
  ];
  const family = (overrides = {}) => makeCtx(EVENTS, {
    ...overrides,
    config: { entities: ['calendar.alex', 'calendar.sam', 'calendar.house'], view: 'agenda', ...(overrides.config ?? {}) },
  });
  const summaries = (root) => [...root.querySelectorAll('.hd-cal__event-summary')].map((n) => n.textContent);

  beforeEach(async () => {
    _resetPeople();
    _resetCalendarView();
    await loadPeople(async () => ({ ok: true, json: async () => ({ people: [ALEX, SAM] }) }));
  });

  afterEach(() => {
    _resetPeople();
    _resetCalendarView();
  });

  it('a legend under the events says which color is whom', async () => {
    const root = await render(family());
    const legend = root.querySelector('.hd-cal .hd-callegend');
    expect([...legend.querySelectorAll('.hd-callegend__name')].map((n) => n.textContent)).toEqual(['Alex', 'Sam', 'Family']);
    // The rail wears the person's color, and the row says the person's name too.
    const dentist = [...root.querySelectorAll('.hd-cal__event')].find((n) => n.textContent.includes('Dentist'));
    expect(dentist.style.getPropertyValue('--event-colour')).toBe('#112233');
    expect(dentist.getAttribute('aria-label')).toMatch(/Alex$/);
  });

  it('no legend for a single calendar', async () => {
    const root = await render(makeCtx([event()]));
    expect(root.querySelector('.hd-callegend')).toBeNull();
  });

  it('a tap on a name shows only theirs here (#129), and Everyone brings the rest back', async () => {
    const root = await render(family());
    expect(summaries(root)).toEqual(['Bins out', 'Dentist', 'Offsite']);
    expect(root.querySelector('.hd-tile__value')?.textContent ?? '').toContain('3 today');
    root.querySelector('.hd-callegend__item[data-lane="person:local_sam"]').click();
    expect(summaries(root)).toEqual(['Offsite']);
    expect(root.querySelector('.hd-tile__value')?.textContent ?? '').toContain('1 today');
    const alex = root.querySelector('.hd-callegend__item[data-lane="person:person_alex"]');
    expect(alex.getAttribute('aria-pressed')).toBe('false');
    root.querySelector('.hd-callegend__item[data-lane="*"]').click();
    expect(summaries(root)).toEqual(['Bins out', 'Dentist', 'Offsite']);
  });

  it('starts at the board\'s default: its hidden calendars are hidden', async () => {
    const root = await render(family({ dashboard: { id: 'kitchen', calendar_hidden: ['calendar.alex'] } }));
    expect(summaries(root)).toEqual(['Bins out', 'Offsite']);
    expect(root.querySelector('.hd-callegend__item[data-lane="person:person_alex"]').classList.contains('is-off')).toBe(true);
  });

  it('a second calendar on the same screen follows a toggle made on the first', async () => {
    const one = await render(family());
    const two = await render(family());
    one.querySelector('.hd-callegend__item[data-lane="person:person_alex"]').click();
    expect(summaries(two)).toEqual(['Dentist']);
  });

  it('side by side: a column a person, the family\'s calendar its own column, all day in the band (#129)', async () => {
    const root = await render(family({ config: { view: 'people' } }));
    const grid = root.querySelector('.hd-calpeople');
    expect(grid).not.toBeNull();
    expect([...grid.querySelectorAll('.hd-calpeople__who')].map((n) => n.textContent)).toEqual(['Alex', 'Sam', 'Family']);
    const [alex, sam, house] = grid.querySelector('.hd-calpeople__day').querySelectorAll('.hd-calpeople__col');
    expect(alex.textContent).toContain('Dentist');
    expect(sam.textContent).toContain('Offsite');
    expect(house.textContent).not.toContain('Bins out');
    expect(grid.querySelector('.hd-calpeople__allday').textContent).toContain('Bins out');
    // Today and tomorrow unless the board says otherwise.
    expect(grid.querySelectorAll('.hd-calpeople__day')).toHaveLength(2);
  });

  it('side by side asks for the days it shows', async () => {
    const ctx = family({ config: { view: 'people', people_days: 3 } });
    await render(ctx);
    const [, start, end] = ctx.api.getCalendarEvents.mock.calls[0];
    expect((new Date(end) - new Date(start)) / 86400000).toBe(3);
  });

  it('on a phone it is the list, with the legend', async () => {
    const root = await render(family({ config: { view: 'people' }, held: true }));
    expect(root.querySelector('.hd-calpeople')).toBeNull();
    expect(root.querySelector('.hd-cal__agenda')).not.toBeNull();
    expect(root.querySelector('.hd-callegend')).not.toBeNull();
  });
});
