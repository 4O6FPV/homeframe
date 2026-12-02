/**
 * The family calendar's view (#57), drawn by the tile (widgets/calendar.js) and
 * the full calendar (pages/window-house.js): whose calendar is whose (the
 * lanes), the legend that says which color is whom and toggles them, and
 * people side by side.
 *
 * People side by side: a column a person, the day's events in their
 * owner's column, the household's calendars in a "Family" column, and an event
 * two people share drawn once, across the top of the day. Drawn by the tile
 * (widgets/calendar.js) and the full calendar (pages/window-house.js).
 *
 * Fetched the first time it is shown (widgets/calendar-lanes.js
 * loadPeopleView), its stylesheet with it (`styled`): the screens' start-up
 * budget (NFR-2) has no room for a view most screens never open, so it is an
 * on-demand chunk, like a language's catalog.
 *
 * Names as well as colors (WCAG 1.4.1): a column is headed by its name, a
 * shared event names everyone in it, and each event's own name says whose.
 */

import { el, NAME, wordGap } from '../core/dom.js';
import { entityList, formatTime, friendlyName, isolate } from '../core/format.js';
import { formatLocale, loadCatalogs, registerCatalog, registerCatalogLoaders, t } from '../core/i18n.js';
import words from '../i18n/en/calendar.json';
import { HEX, colourFor } from '../core/calendar-owners.js';
import { onWake } from '../core/rest.js';
import { chip } from '../pages/window-parts.js';
import sheetUrl from './calendar-people.css?url';

/** A lane is hidden when every calendar in it is. */
export function laneHidden(lane, hidden) {
  return lane.calendars.every((id) => hidden.has(id));
}

/** The household's lane key: shared calendars and those nobody owns. */
export const FAMILY = 'family';

const DAY_MS = 86400_000;
const BARE_DATE = /^\d{4}-\d\d-\d\d$/;

const midnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
// A day on by the calendar, not by 24 hours: a clock change is not a day.
const nextDay = (d) => {
  const n = new Date(d);
  n.setDate(n.getDate() + 1);
  return n;
};

/* Its words come with it (i18n/<tag>/calendar.json, the screens' catalog's
 * format): English here, another language's fetched when it is said. They
 * are not in screens.json because that one is loaded at start (NFR-2). */
registerCatalog('en', words);
registerCatalogLoaders(import.meta.glob(['../i18n/*/calendar.json', '!../i18n/en/**'], { import: 'default' }));

/**
 * This view's stylesheet, linked once (a file of the build, so the
 * Content-Security-Policy's 'self' allows it). Resolved once it has loaded, so
 * the columns are never drawn unstyled; or after a few seconds, so a sheet that
 * never answers cannot hold the calendar back for good.
 */
export function styled(doc = document) {
  // The words of the language this screen speaks, alongside.
  const said = loadCatalogs().catch(() => {});
  if (doc.querySelector('link[data-hf-calpeople]')) return said;
  return Promise.all([said, new Promise((resolve) => {
    const link = doc.createElement('link');
    link.rel = 'stylesheet';
    link.href = sheetUrl;
    link.dataset.hfCalpeople = '';
    link.addEventListener('load', () => resolve(), { once: true });
    link.addEventListener('error', () => resolve(), { once: true });
    setTimeout(resolve, 3000);
    doc.head.append(link);
  })]);
}

/**
 * The lanes of these calendars: [{ key, name, calendars, person }], each with its color.
 *
 * @param {string[]} calendars  the calendars this view shows, in the board's order
 * @param {object[]} people     /api/people records (id, name, calendars and their color)
 * @param {object}   options
 * @param {(id: string) => string} options.nameOf     a calendar's name
 * @param {(id: string) => string} [options.ownColour] a calendar's own color, if it has one
 */
export function calendarLanes(calendars, people = [], { nameOf = (id) => id, ownColour = () => '' } = {}) {
  const shown = [...new Set(calendars ?? [])];
  const owners = new Map(shown.map((id) => [id, []]));
  for (const person of people ?? []) {
    for (const id of person?.calendars ?? []) owners.get(id)?.push(person);
  }
  const lanes = [];
  for (const person of people ?? []) {
    const own = shown.filter((id) => owners.get(id).length === 1 && owners.get(id)[0] === person);
    if (!own.length) continue;
    lanes.push({
      key: `person:${person.id}`,
      name: person.name || person.display_name || person.id,
      colour: HEX.test(person.colour ?? '') ? person.colour : colourFor(own[0], ownColour(own[0])),
      calendars: own,
      person: true,
    });
  }
  const rest = shown.filter((id) => owners.get(id).length !== 1);
  if (lanes.length && rest.length) {
    lanes.push({
      key: FAMILY,
      name: t('calendar.family'),
      colour: unusedColour(colourFor(rest[0], ownColour(rest[0])), lanes),
      calendars: rest,
      person: false,
    });
  } else {
    for (const id of rest) {
      lanes.push({ key: id, name: nameOf(id), colour: colourFor(id, ownColour(id)), calendars: [id], person: false });
    }
  }
  return lanes;
}

/* Colors the Family lane may take instead when its calendar's color is
 * already a person's: a legend of two identical dots says nothing. */
const SPARE = ['#31c7c7', '#a371f7', '#d29922', '#f778ba', '#3fb950', '#e8595c', '#f5a524', '#4b8bf5'];

function unusedColour(colour, lanes) {
  const taken = new Set(lanes.map((lane) => lane.colour.toLowerCase()));
  return taken.has(colour.toLowerCase()) ? SPARE.find((spare) => !taken.has(spare)) ?? colour : colour;
}

/** calendar id -> its lane. */
export function laneIndex(lanes) {
  const out = new Map();
  for (const lane of lanes) for (const id of lane.calendars) out.set(id, lane);
  return out;
}

/**
 * The legend: null when there is one lane or none (a single calendar needs no
 * key). `onToggle(lane)` is called on a tap.
 */
export function laneLegend(lanes, hidden, onToggle) {
  if (!lanes || lanes.length < 2) return null;
  return el('div', {
    class: 'hd-callegend',
    attrs: { role: 'group', 'aria-label': t('calendar.legend.toggle') },
    children: lanes.map((lane) => {
      const off = laneHidden(lane, hidden);
      const parts = [
        el('span', { class: 'hd-callegend__dot', style: { '--lane-colour': lane.colour }, attrs: { 'aria-hidden': 'true' } }),
        el('span', { class: 'hd-callegend__name', text: lane.name, attrs: { ...NAME } }),
      ];
      return el('button', {
        class: ['hd-callegend__item', off ? 'is-off' : null],
        attrs: {
          type: 'button',
          'data-control': '',
          'data-lane': lane.key,
          // The name is the control's name; whether it is showing is its state.
          'aria-pressed': off ? 'false' : 'true',
        },
        children: parts,
        on: {
          click: (event) => {
            event.stopPropagation();
            onToggle(lane);
          },
        },
      });
    }),
  });
}

/**
 * The events as the lanes see them: one entry per happening, with the lanes
 * it belongs to. The same party on Alex's and Sam's calendars is one event of
 * two lanes (drawn once, across their columns), not two copies side by side.
 * Matched by uid when both have one, else by title and times.
 *
 * @returns {{ raw: object, lanes: object[], calendars: string[] }[]}
 */
export function laneEvents(events, lanes) {
  const index = laneIndex(lanes);
  const byKey = new Map();
  const out = [];
  for (const raw of events ?? []) {
    const lane = index.get(raw?.entity_id);
    if (!lane) continue;
    const start = raw.start?.dateTime ?? raw.start?.date ?? raw.start ?? '';
    const end = raw.end?.dateTime ?? raw.end?.date ?? raw.end ?? '';
    const key = `${String(raw.summary ?? '').trim().toLowerCase()}\u0000${start}\u0000${end}`;
    const same = byKey.get(key);
    if (same && !same.calendars.includes(raw.entity_id) && (!raw.uid || !same.raw.uid || raw.uid === same.raw.uid)) {
      same.calendars.push(raw.entity_id);
      if (!same.lanes.includes(lane)) same.lanes.push(lane);
      continue;
    }
    const entry = { raw, lanes: [lane], calendars: [raw.entity_id] };
    byKey.set(key, entry);
    out.push(entry);
  }
  return out;
}

/** Whether any of an event's calendars is shown. */
export function eventShown(entry, hidden) {
  return entry.calendars.some((id) => !hidden.has(id));
}

/** An event's start and end as dates, and whether it is all day. */
export function spanOf(raw) {
  const startRaw = raw?.start?.dateTime ?? raw?.start?.date ?? raw?.start ?? raw?.start_time ?? '';
  const endRaw = raw?.end?.dateTime ?? raw?.end?.date ?? raw?.end ?? raw?.end_time ?? '';
  const allDay = typeof startRaw === 'string' && BARE_DATE.test(startRaw);
  // A bare date is that day at midnight here, not midnight UTC.
  const at = (value) => (typeof value === 'string' && BARE_DATE.test(value) ? new Date(`${value}T00:00:00`) : new Date(value));
  const start = at(startRaw);
  let end = endRaw ? at(endRaw) : new Date(start);
  if (Number.isNaN(end.getTime()) || end < start) end = new Date(start);
  // An all-day event's end is the day after it (exclusive); one sent without
  // an end is the one day.
  if (allDay && end <= start) end = nextDay(start);
  return { start, end, allDay };
}

/** "Today", "Tomorrow", "Friday, Jan 16". */
export function laneDayName(day, now = new Date()) {
  const diff = Math.round((midnight(day) - midnight(now)) / DAY_MS);
  if (diff === 0) return t('calendar.today');
  if (diff === 1) return t('calendar.tomorrow');
  return day.toLocaleDateString(formatLocale(), { weekday: 'long', month: 'short', day: 'numeric' });
}

/** When, in words: "All day", "9:00 AM – 10:00 AM". */
export function laneWhen(span) {
  if (span.allDay) return t('calendar.allDay');
  return [formatTime(span.start), span.end > span.start ? formatTime(span.end) : null].filter(Boolean).join(' – ');
}

/**
 * The days of the side-by-side view: [{ day, shared: [entry], cells: Map(lane key -> [entry]) }],
 * each entry `{ ...laneEvent, span }`. An all-day event is on every day it
 * covers; a timed one on the day it starts. Hidden lanes' events are left out.
 */
export function laneDays(entries, lanes, hidden, { now = new Date(), days = 2 } = {}) {
  const first = midnight(now);
  const out = [];
  for (let d = first, i = 0; i < Math.max(1, days); d = nextDay(d), i += 1) {
    out.push({ day: d, shared: [], cells: new Map(lanes.map((lane) => [lane.key, []])) });
  }
  for (const entry of entries) {
    if (!eventShown(entry, hidden)) continue;
    const span = spanOf(entry.raw);
    if (Number.isNaN(span.start.getTime())) continue;
    const showing = entry.lanes.filter((lane) => !laneHidden(lane, hidden));
    for (const slot of out) {
      const dayEnd = nextDay(slot.day);
      const covers = span.allDay
        ? span.start < dayEnd && span.end > slot.day
        : span.start >= slot.day && span.start < dayEnd;
      if (!covers) continue;
      const item = { ...entry, lanes: showing, span };
      if (showing.length > 1) slot.shared.push(item);
      else slot.cells.get(showing[0].key)?.push(item);
    }
  }
  const order = (a, b) => (Number(b.span.allDay) - Number(a.span.allDay)) || (a.span.start - b.span.start);
  for (const slot of out) {
    slot.shared.sort(order);
    for (const list of slot.cells.values()) list.sort(order);
  }
  return out;
}

/** One event in a column (or across the top): its rail, its title, when. */
function laneEvent(item, onOpen) {
  const when = laneWhen(item.span);
  const summary = String(item.raw.summary ?? '').trim() || t('calendar.busy');
  const who = item.lanes.map((lane) => isolate(lane.name)).join(', ');
  const label = [isolate(summary), when, who].filter(Boolean).join(', ');
  const children = [
    el('span', { class: 'hd-calpeople__rail', attrs: { 'aria-hidden': 'true' } }),
    el('span', {
      class: 'hd-calpeople__main',
      children: [
        el('span', { class: 'hd-calpeople__summary', text: summary, attrs: { ...NAME } }),
        wordGap(),
        el('span', {
          class: 'hd-calpeople__when',
          text: item.lanes.length > 1 ? `${when} · ${who}` : when,
        }),
      ],
    }),
  ];
  const opens = typeof onOpen === 'function' && onOpen(item, true);
  return el(opens ? 'button' : 'div', {
    class: ['hd-calpeople__event', item.span.allDay ? 'is-allday' : null],
    style: { '--lane-colour': item.lanes[0]?.colour ?? '' },
    attrs: opens
      ? { type: 'button', 'data-control': '', 'aria-label': label }
      : { 'aria-label': label, role: 'note' },
    children,
    on: opens
      ? {
          click: (native) => {
            native.stopPropagation();
            onOpen(item, false);
          },
        }
      : {},
  });
}

/**
 * People side by side: a column a lane that is showing, a row a day.
 *
 * `onOpen(item, probe)`: with `probe` true, whether the event opens at all
 * (an event sheet only offers what it can do); with `probe` false, open it.
 */
export function lanesSideBySide(entries, lanes, hidden, { now = new Date(), days = 2, onOpen = null } = {}) {
  const showing = lanes.filter((lane) => !laneHidden(lane, hidden));
  if (!showing.length) {
    return el('p', { class: 'hd-calpeople__empty', text: t('calendar.allHidden') });
  }
  const slots = laneDays(entries, showing, hidden, { now, days });
  const head = el('div', {
    class: 'hd-calpeople__head',
    attrs: { 'aria-hidden': 'true' },
    children: showing.map((lane) => el('div', {
      class: 'hd-calpeople__who',
      style: { '--lane-colour': lane.colour },
      children: [
        el('span', { class: 'hd-calpeople__dot' }),
        el('span', { class: 'hd-calpeople__name', text: lane.name, attrs: { ...NAME } }),
      ],
    })),
  });
  return el('div', {
    class: 'hd-calpeople',
    style: { '--lanes': String(showing.length) },
    children: [
      head,
      ...slots.map((slot) => el('section', {
        class: ['hd-calpeople__day', slot.day.getTime() === midnight(now).getTime() ? 'is-today' : null],
        children: [
          el('h4', { class: 'hd-calpeople__day-title', text: laneDayName(slot.day, now) }),
          slot.shared.length
            ? el('div', {
                class: 'hd-calpeople__shared',
                attrs: { role: 'group', 'aria-label': t('calendar.together') },
                children: slot.shared.map((item) => laneEvent(item, onOpen)),
              })
            : null,
          el('div', {
            class: 'hd-calpeople__cols',
            children: showing.map((lane) => {
              const list = slot.cells.get(lane.key) ?? [];
              return el('div', {
                class: 'hd-calpeople__col',
                style: { '--lane-colour': lane.colour },
                attrs: { role: 'group', 'aria-label': lane.name },
                children: list.length
                  ? list.map((item) => laneEvent(item, onOpen))
                  : [el('span', { class: 'hd-calpeople__free', text: t('calendar.free') })],
              });
            }),
          }),
        ].filter(Boolean),
      })),
    ],
  });
}

/* The narrowest a person's column may be before the side-by-side view gives
 * way to the list: a title of a word or two and a time, at the tile's scale. */
const MIN_LANE_PX = 120;

/**
 * The calendar tile's family parts (widgets/calendar.js): its lanes, whether
 * it is side by side (never on a phone, nor where a column a person does not
 * fit `width`: there it is the list; 0 is a tile not laid out yet), the
 * side-by-side view to draw, and the legend.
 */
export function tileFamily(ctx, events, { people, view, width, days, onOpen }) {
  const hidden = hiddenCalendars(ctx.dashboard);
  const lanes = lanesFor(entityList(ctx.config), events, people, ctx.states);
  const showing = Math.max(1, lanes.filter((lane) => !laneHidden(lane, hidden)).length);
  const sideBySide = view === 'people' && !ctx.held && lanes.length > 1 && (!width || width >= showing * MIN_LANE_PX);
  return {
    lanes,
    laneOf: laneIndex(lanes),
    sideBySide,
    grid: () => lanesSideBySide(laneEvents(events, lanes), lanes, hidden, { now: new Date(), days, onOpen }),
    legend: laneLegend(lanes, hidden, (lane) => toggleLane(ctx.dashboard, lane)),
    hidden,
  };
}

/** Lanes named as the house names them: a calendar's own color, else its entity's. */
function lanesFor(calendars, events, people, states = {}, nameOf = (id) => friendlyName(states?.[id], {}, id)) {
  const own = new Map();
  for (const raw of events) {
    if (typeof raw?.colour === 'string' && HEX.test(raw.colour)) own.set(raw.entity_id, raw.colour);
  }
  return calendarLanes(calendars, people, {
    nameOf,
    ownColour: (id) => own.get(id) ?? states?.[id]?.attributes?.colour ?? '',
  });
}

/**
 * The full calendar's family parts (pages/window-house.js): its lanes, the
 * legend with List or Side by side when `mode` is given ({ current, pick }; a
 * phone has no choice), and a `body` in place of the list when there is one:
 * people side by side (today and tomorrow), or the word that every calendar
 * is hidden. An event opens (`edit(event, rights)`) only where it can be
 * aimed at (its uid) and changed or deleted, as the list's rows do.
 */
export function sheetFamily({ calendars, events, people, nameOf, board, mode, editable, edit }) {
  const hidden = hiddenCalendars(board);
  const onToggle = (lane) => toggleLane(board, lane);
  const lanes = lanesFor(calendars, events, people, {}, nameOf);
  const many = lanes.length > 1;
  const side = many && mode?.current === 'people';
  return {
    many,
    hidden,
    laneOf: laneIndex(lanes),
    legend: many ? sheetLegend(lanes, hidden, onToggle, mode) : [],
    body: side
      ? lanesSideBySide(laneEvents(events, lanes), lanes, hidden, {
        days: 2,
        onOpen: ({ raw }, probe) => {
          const rights = editable?.[raw.entity_id] ?? [];
          const opens = Boolean(edit && raw.uid) && (rights.includes('update') || rights.includes('delete'));
          if (opens && !probe) edit(raw, rights);
          return opens;
        },
      })
      : many && lanes.every((lane) => laneHidden(lane, hidden))
        ? el('p', { class: 'hd-win__empty', text: t('calendar.allHidden') })
        : null,
  };
}

function sheetLegend(lanes, hidden, onToggle, mode) {
  const choice = (name, text) => {
    const button = chip(text, () => mode.pick(name), { solid: mode.current === name });
    button.setAttribute('aria-pressed', mode.current === name ? 'true' : 'false');
    return button;
  };
  const modes = mode
    ? el('div', {
      class: 'hd-win__agenda-modes',
      attrs: { role: 'group', 'aria-label': t('calendar.view.label') },
      children: [choice('list', t('calendar.view.list')), choice('people', t('calendar.view.people'))],
    })
    : null;
  return [laneLegend(lanes, hidden, onToggle), modes].filter(Boolean);
}

// --- what this screen is showing ------------------------------------------
//
// Per screen and for a while: a lane tapped off stays off on this screen (the
// tile and the full calendar agree) until the screen next rests, then it is
// the board's default again (`Dashboard.calendar_hidden`).

const views = new Map(); // board id -> { defaults, hidden: Set<calendar id> }
const listeners = new Set();
let wakeHooked = false;

function boardKey(board) {
  return String(board?.id ?? '');
}

function defaultsOf(board) {
  return (Array.isArray(board?.calendar_hidden) ? board.calendar_hidden : []).filter((id) => typeof id === 'string');
}

function notify() {
  for (const listener of [...listeners]) listener();
}

/**
 * The calendars this screen is hiding on this board: the board's default
 * until somebody taps a lane, and again once the default changes or the
 * screen has rested.
 */
export function hiddenCalendars(board) {
  if (!wakeHooked) {
    wakeHooked = true;
    onWake(() => {
      if (!views.size) return;
      views.clear();
      notify();
    });
  }
  const key = boardKey(board);
  const defaults = defaultsOf(board);
  const said = defaults.join(',');
  let view = views.get(key);
  if (!view || view.defaults !== said) {
    view = { defaults: said, hidden: new Set(defaults) };
    views.set(key, view);
  }
  return view.hidden;
}

/** Show a lane's calendars if it is hidden, else hide them; every view on this screen redraws. */
export function toggleLane(board, lane) {
  const hidden = hiddenCalendars(board);
  const off = laneHidden(lane, hidden);
  for (const id of lane.calendars) {
    if (off) hidden.delete(id);
    else hidden.add(id);
  }
  notify();
}

/** Called when a lane is shown or hidden on this screen. Returns an unsubscribe. */
export function onCalendarView(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Reset for tests. */
export function _resetCalendarView() {
  views.clear();
  listeners.clear();
}
