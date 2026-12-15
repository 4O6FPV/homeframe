/**
 * The calendar sheet: the next two weeks as a list, side by side or a month,
 * where events are opened and added (window-event.js).
 *
 * Code loaded on demand (issue 75, core/lazy.js), like the event editor: it is
 * opened by a person from the house menu, and most screens never open it, so
 * the start-up bundle does not carry it (frontend/scripts/check-bundle-budget.mjs).
 * window-house.js holds `calendarPart`, which fetches it ahead in idle time.
 */

import { el, icon as iconEl, wordGap } from '../core/dom.js';
import { ICONS } from '../core/icons.js';
import { isoDay } from './meals-day.js';
import { formatTime, isolate } from '../core/format.js';
import { colourFor, familyView, loadFamilyView } from '../core/calendar-owners.js';
import { loadPeople, onPeopleLoaded, peopleList } from '../core/people.js';
import { chip, label, row, rowLevel, rowName, rowOpen, rows } from './window-parts.js';
import { formatLocale, t } from '../core/i18n.js';
import { onWake } from '../core/rest.js';
import { DAY_MS, dayName, eventEditor, midnight } from './window-house.js';

const startOf = (event) => {
  const raw = event.start?.dateTime ?? event.start?.date ?? event.start;
  // A bare date is that day at midnight here, not midnight UTC.
  return typeof raw === 'string' && /^\d{4}-\d\d-\d\d$/.test(raw) ? new Date(`${raw}T00:00:00`) : new Date(raw);
};
const isAllDay = (event) => {
  const raw = event.start?.date ?? event.start;
  return typeof raw === 'string' && /^\d{4}-\d\d-\d\d$/.test(raw);
};
const endOf = (event) => {
  const raw = event.end?.dateTime ?? event.end?.date ?? event.end;
  if (!raw) return startOf(event);
  return typeof raw === 'string' && /^\d{4}-\d\d-\d\d$/.test(raw) ? new Date(`${raw}T00:00:00`) : new Date(raw);
};

/**
 * Events by day from now: [{day, name, items: [{time, summary, entityId, allDay, event}]}].
 * An all-day event spanning days shows on each of them; one that has ended is gone.
 */
function nextDay(d) {
  const n = new Date(d);
  n.setDate(n.getDate() + 1);
  return n;
}

export function agendaDays(events = [], now = new Date(), days = 14) {
  const out = new Map();
  const first = midnight(now);
  for (const event of events) {
    const start = startOf(event);
    const end = endOf(event);
    if (Number.isNaN(start.getTime()) || end <= now) continue;
    const allDay = isAllDay(event);
    // Day by calendar day (setDate), not +24 h: the fall-back day is 25 h long,
    // and 24 h after its midnight is 23:00 the same day, so an all-day event
    // was listed twice under it.
    const last = new Date(first); last.setDate(last.getDate() + days);
    for (let d = new Date(Math.max(midnight(start), first)); d < last; d = nextDay(d)) {
      if (!allDay && d.getTime() !== midnight(start).getTime()) break;
      if (allDay && d >= end) break;
      const key = d.toDateString();
      if (!out.has(key)) out.set(key, { day: new Date(d), name: dayName(d, now), items: [] });
      out.get(key).items.push({
        at: allDay ? d : start,
        time: allDay ? 'All day' : formatTime(start),
        summary: String(event.summary ?? '').replace(/!+$/, '').trim() || 'Busy',
        entityId: event.entity_id ?? '',
        colour: event.colour ?? '',
        allDay,
        repeats: Boolean(event.rrule || event.recurrence_id),
        event,
      });
      if (!allDay) break;
    }
  }
  return [...out.values()]
    .sort((a, b) => a.day - b.day)
    .map((d) => ({ ...d, items: d.items.sort((a, b) => (b.allDay - a.allDay) || (a.at - b.at)) }));
}

// The last fortnight each set of calendars showed: a sheet opened again paints
// it at once and refreshes under it, rather than a "Loading" line that flips.
const lastEvents = new Map();
// List, side by side or month: how this screen last showed its calendar, kept
// while it runs, so the sheet opens the way it was left.
let lastMode = 'list';
/** Show the calendar as a list, side by side or a month from now on (the crawl's family variants). */
export const setCalendarMode = (mode) => { lastMode = mode; };
// The month shown (its 1st): kept across a day opened and Back, this month
// again once the screen has rested.
let shownMonth = null;
onWake(() => { shownMonth = null; });
const thisMonth = (now = new Date()) => new Date(now.getFullYear(), now.getMonth(), 1);

/** What a month view reads: a week either side of the month, so its first and
 * last weeks are whole whatever day a week starts on. */
export function monthSpan(month) {
  const start = new Date(month.getFullYear(), month.getMonth(), 1 - 7);
  const end = new Date(month.getFullYear(), month.getMonth() + 1, 1 + 7);
  return { start, end };
}

/* "Repeats", in the calendar's words when they are here (they come with the
 * family view, which every calendar sheet loads). */
const repeatsWord = () => (familyView() ? t('calendar.repeat.icon') : 'Repeats');

/** A list row's parts (the calendar's list and a day of the month): its
 *  colors, when, what, whose; a shared event once, every person's dot. In the
 *  day's all-day band (`band`), no time: the band says it. */
function eventRow(item, fam, editable, edit, { band = false } = {}) {
  const lanes = item.event?.hfLanes ?? [fam?.laneOf.get(item.entityId)].filter(Boolean);
  const who = fam?.many && lanes.length ? lanes.map((lane) => isolate(lane.name)).join(', ') : null;
  const dots = lanes.length ? lanes.map((lane) => lane.colour) : [colourFor(item.entityId, item.colour)];
  const repeats = Boolean(item.repeats ?? (item.event?.rrule || item.event?.recurrence_id));
  // Made here, not yet taken by Google or Microsoft (#239): said as a task's is.
  const waiting = item.event?.waiting === true;
  const parts = [
    el('span', {
      class: ['hd-win__agenda-dots', dots.length > 1 ? 'is-shared' : null],
      attrs: { 'aria-hidden': 'true' },
      children: dots.map((colour) => el('span', { class: 'hd-win__agenda-dot', style: { background: colour } })),
    }),
    band ? null : el('span', { class: 'hd-win__agenda-time', text: item.time }),
    // Its name, and under it "Waiting to sync" while Google or Microsoft has not taken it.
    waiting
      ? el('span', { class: 'hd-win__agenda-what', children: [rowName(item.summary), el('span', { class: 'hd-win__agenda-waiting', text: t('todo.waiting') })] })
      : rowName(item.summary),
    // A repeating event says so (#129): the icon, and the word for a reader.
    repeats ? el('span', { class: 'hd-win__agenda-repeat', children: [iconEl(ICONS.repeat, { size: 18 })] }) : null,
    who ? Object.assign(rowLevel(), { textContent: who }) : null,
  ].filter(Boolean);
  // An event opens only where it can be aimed at (its uid) and changed: a
  // shared one by the first calendar of it this screen may change.
  const copies = item.event?.hfCopies ?? [item.event];
  const target = copies.find((copy) => copy?.uid
    && (editable[copy.entity_id] ?? []).some((verb) => verb === 'update' || verb === 'delete'));
  // The name holds what the row shows, in the order it shows it (Label in
  // Name, WCAG 2.5.3): when, what, whose; then what only the name says (an
  // all-day band's "All day" before, "Repeats" after). A word space between
  // the parts, so the text read off the row is the same words (wordGap).
  const said = [item.time, isolate(item.summary), who, repeats ? repeatsWord() : null,
    waiting ? t('todo.waiting') : null].filter(Boolean).join(', ');
  const spaced = parts.flatMap((part, index) => (index ? [wordGap(), part] : [part]));
  const node = row(target && edit ? [rowOpen(spaced, () => edit(target, editable[target.entity_id]), said)] : parts,
    ['hd-win__row--solo', band ? 'hd-win__row--band' : null].filter(Boolean));
  if (band) node.style.setProperty('--lane-colour', dots[0]);
  // A row that opens says "Repeats" in its name; one that does not, by the icon.
  const mark = node.querySelector('.hd-win__agenda-repeat');
  if (mark && target && edit) mark.setAttribute('aria-hidden', 'true');
  else if (mark) Object.entries({ role: 'img', 'aria-label': repeatsWord() }).forEach(([k, v]) => mark.setAttribute(k, v));
  return node;
}

/**
 * A day of the list: its name, its meal (#129), its all-day events as a band
 * at the top (#129), then its timed events a row each.
 */
function agendaDay(d, fam, editable, edit, mealOf) {
  const band = d.items.filter((item) => item.allDay);
  const timed = d.items.filter((item) => !item.allDay);
  return el('div', {
    class: 'hd-win__agenda-day',
    children: [
      d.name ? label(d.name) : null,
      mealOf?.(d.day) ?? null,
      shiftsLine(fam?.shifts?.(d.day) ?? []),
      band.length
        ? el('div', {
          class: 'hd-win__agenda-allday',
          attrs: { role: 'group', 'aria-label': t('calendar.allDay') },
          children: band.map((item) => eventRow(item, fam, editable, edit, { band: true })),
        })
        : null,
      timed.length ? rows(timed.map((item) => eventRow(item, fam, editable, edit))) : null,
    ].filter(Boolean),
  });
}

/* The meal plan's days as the calendar shows them: date -> the meal to name
 * (dinner first, else the day's first), from Mealie's week (api.mealWeek). */
export function mealsByDay(week) {
  const out = new Map();
  for (const day of week?.days ?? []) {
    const meals = (day?.meals ?? []).filter((meal) => meal?.title || meal?.recipe?.name);
    const meal = meals.find((m) => m.slot === 'dinner') ?? meals[0];
    if (meal) out.set(String(day.date), { slot: meal.slot ?? 'dinner', title: meal.title || meal.recipe.name });
  }
  return out;
}

/** The day's shifts (#129): "Alex: Nights · Sam: Off", each with its person's dot. */
function shiftsLine(shifts) {
  if (!shifts.length) return null;
  return el('p', {
    class: 'hd-calday__shifts',
    children: shifts.map((shift) => el('span', {
      class: 'hd-calday__shift',
      children: [
        el('span', { class: 'hd-win__agenda-dot', style: { background: shift.colour }, attrs: { 'aria-hidden': 'true' } }),
        el('span', { text: t('calendar.shift', { name: shift.name, shift: shift.label }), attrs: { dir: 'auto' } }),
      ],
    })),
  });
}

/** "Dinner: Tacos" under a day's name, with the plate. */
function mealLine(meal) {
  if (!meal) return null;
  const words = familyView() ? t('calendar.meal', { slot: meal.slot, meal: meal.title }) : `Dinner: ${meal.title}`;
  return el('p', {
    class: 'hd-calday__meal',
    children: [iconEl(ICONS.food ?? ICONS.calendar, { size: 18 }), el('span', { text: words, attrs: { dir: 'auto' } })],
  });
}

/**
 * The calendars that are links Homeframe reads itself and could not read just
 * now (backend standalone/hub.py: `error`, and `read_at` when it last could):
 * "School could not be read just now; showing what it said at 7:10 AM".
 * A school's feed that is down shows its last copy, and says so.
 */
export function feedTrouble(calendars, states, nameOf) {
  return calendars
    .map((id) => ({ id, attributes: states?.[id]?.attributes ?? {} }))
    .filter(({ attributes }) => attributes.error && attributes.source)
    .map(({ id, attributes }) => {
      const at = attributes.read_at ? new Date(attributes.read_at) : null;
      const known = at && !Number.isNaN(at.getTime());
      const when = known
        ? (midnight(at).getTime() === midnight(new Date()).getTime() ? formatTime(at)
          : `${at.toLocaleDateString(formatLocale(), { weekday: 'short' })} ${formatTime(at)}`)
        : '';
      return familyView()
        ? t(known ? 'calendar.feed.stale' : 'calendar.feed.never', { name: nameOf(id), when })
        : `${nameOf(id)} could not be read just now`;
    });
}

/**
 * The calendar sheet: two weeks of every house calendar, a row an event.
 *
 * With `open` it is also where events are added and changed: the server says
 * what this screen may do to each calendar (its features in Home Assistant,
 * and for a wall, whether its board allows it), and only that is offered — an
 * "Add event" when some calendar takes new events, and a row that opens when
 * its event may be changed or deleted. A read-only calendar's rows stay rows.
 * `open(built)` shows the event sheet (Back returns here); `reopen()` comes back
 * once it has saved, and reads the calendars again.
 */
export function calendarSheet(api, calendars, nameOf = (id) => id, {
  open = null, reopen = null, board = null, people = peopleList, sideBySide = true,
  states = () => ({}), meals = false,
} = {}) {
  const body = el('div', { class: 'hd-win__agenda' });
  // A linked calendar that could not be read just now: said, its last copy shown.
  const trouble = el('p', { class: 'hd-win__agenda-trouble', attrs: { role: 'status', hidden: '' } });
  // The week's meals beside the days (#129): date -> { slot, title }.
  let mealDays = new Map();
  const mealOf = (day) => mealLine(mealDays.get(isoDay(day)));
  const actions = el('div', { class: 'hd-win__agenda-actions', attrs: { hidden: '' } });
  // Which color is whom, and the toggles; then List or Side by side (#57).
  const legend = el('div', { class: 'hd-win__agenda-legend', attrs: { hidden: '' } });
  const key = calendars.join(',');
  const editing = Boolean(open && api?.getCalendarEditable);
  let gone = false;
  let shown = null;
  // The lanes, legend and side-by-side view are fetched the first time a
  // calendar of several calendars is shown (NFR-2); this is whether that failed.
  let familyFailed = false;
  let stopView = null;
  // How it is shown here: a phone has the list only.
  const current = () => (sideBySide ? lastMode : 'list');
  // A lane toggled, the people or the family view arriving: drawn again from
  // the events in hand. Hoisted: the first paint (from the last answer) may
  // already need it.
  function repaint() {
    if (!gone && shown) paintEvents(shown);
  }
  const done = () => {
    lastEvents.delete(key);
    lastEvents.delete(span().key);
    reopen?.();
  };
  // The editor's code, waited for when a tap beat the fetch ahead; not opened
  // when the calendar sheet went meanwhile.
  const withEditor = (make) => {
    if (eventEditor.loaded) {
      open(make(eventEditor.loaded.eventSheet));
      return;
    }
    eventEditor.load().then(({ eventSheet }) => { if (!gone) open(make(eventSheet)); },
      (error) => console.error('homeframe: the event editor could not be loaded', error));
  };
  // What a calendar cannot do with a repeating event (`edit_limits`, sent by
  // the server for Google, Microsoft and CalDAV calendars): the sheet does not offer it.
  const limitsOf = (id) => {
    const said = states()?.[id]?.attributes?.edit_limits;
    return Array.isArray(said) ? said : [];
  };
  const edit = (event, rights) => withEditor((eventSheet) => eventSheet({ api, event, rights, nameOf, limitsOf, onDone: done }));
  // The month's day: its events, a row each (a shared event once).
  // Its all-day events in the band at its top, its meal, then its timed rows (#129).
  const openDay = (fam, editable) => (day, items) => open?.({
    title: dayName(day),
    icon: 'calendar',
    wide: true,
    sections: [items.length
      ? agendaDay({
        day,
        name: '',
        items: items.map(({ raw, lanes, copies, span }) => ({
          // Its words are the family view's (i18n/<tag>/calendar.json), here whenever a month is.
          time: span.allDay ? t('calendar.allDay') : formatTime(span.start),
          summary: String(raw.summary ?? '').replace(/!+$/, '').trim() || t('calendar.busy'),
          entityId: raw.entity_id ?? '',
          colour: raw.colour ?? '',
          allDay: span.allDay,
          event: { ...raw, hfLanes: lanes, hfCopies: copies },
        })),
      }, fam, editable, open ? edit : null, mealOf)
      : el('p', { class: 'hd-win__empty', text: t('calendar.month.nothing') })],
    paint: () => {},
  });
  const paintEvents = (read) => {
    shown = read;
    const { events = [], editable = {} } = read;
    const family = familyView();
    // Drawn by the family view, whatever the number of calendars: the month,
    // the all-day band's and the repeats' words, the legend's view choice.
    if (!family && !familyFailed) {
      // Drawn once they are here, so what the board hides never shows first.
      loadFamilyView().then(repaint, () => { familyFailed = true; repaint(); });
      return;
    }
    // A lane shown or hidden (here, or on a calendar tile on this screen) redraws.
    if (family && !stopView) stopView = family.onCalendarView(repaint);
    const problems = feedTrouble(calendars, states(), nameOf);
    trouble.hidden = !problems.length;
    trouble.textContent = problems.join(' · ');
    const fam = family?.sheetFamily({
      calendars, events, people: people(), nameOf, board, states: states(),
      extras: { dayLine: mealOf },
      mode: sideBySide ? { current: current(), pick } : null,
      editable,
      edit: open ? edit : null,
      month: {
        month: shownMonth ?? thisMonth(),
        // The new month at once (its title, and what is already known of it), then read.
        go: (month) => {
          shownMonth = month;
          if (lastEvents.has(span().key)) shown = lastEvents.get(span().key);
          repaint();
          load();
        },
        // Four bars a week where a screen is tall enough, three elsewhere.
        rows: (globalThis.innerHeight ?? 0) >= 1000 ? 4 : 3,
        onDay: open ? (day, items) => openDay(fam, editable)(day, items) : null,
      },
    });
    legend.hidden = !fam?.legend.length;
    legend.replaceChildren(...(fam?.legend ?? []));
    const creatable = calendars.filter((id) => editable[id]?.includes('create'));
    actions.hidden = !creatable.length;
    actions.replaceChildren(...(creatable.length
      ? [chip('Add event', () => withEditor((eventSheet) => eventSheet({ api, calendars: creatable, nameOf, limitsOf, onDone: done })), { iconName: 'calendar' })]
      : []));
    if (fam?.body) {
      body.replaceChildren(fam.body);
      return;
    }
    // What this screen hides left out, then a shared event once (#81).
    const days = agendaDays(fam ? fam.merge(events.filter((event) => !fam.hidden.has(event?.entity_id))) : events);
    if (!days.length) {
      body.replaceChildren(el('p', { class: 'hd-win__empty', text: 'Nothing in the next two weeks' }));
      return;
    }
    // Its lane's color and name (a person's, when the calendar is theirs).
    body.replaceChildren(...days.map((d) => agendaDay(d, fam, editable, open ? edit : null, mealOf)));
  };
  // The fortnight from now, or the month shown: what is read, and the last answer's key.
  const span = () => {
    if (current() !== 'month') {
      const now = new Date();
      return { start: now, end: new Date(now.getTime() + 14 * DAY_MS), key };
    }
    const month = shownMonth ?? thisMonth();
    return { ...monthSpan(month), key: `${key}|${month.getFullYear()}-${month.getMonth()}` };
  };
  let asked = 0;
  const load = async () => {
    const { start, end, key: said } = span();
    const ask = ++asked;
    try {
      const read = editing
        ? await api.getCalendarEditable(calendars, start, end)
        : { events: await api?.getCalendarEvents?.(calendars, start, end) ?? [] };
      lastEvents.set(said, read);
      // Only the latest question's answer is drawn: months stepped through quickly arrive in any order.
      if (!gone && ask === asked) paintEvents(read);
    } catch {
      if (!gone && ask === asked) body.replaceChildren(el('p', { class: 'hd-win__empty', text: 'The calendar did not answer' }));
    }
  };
  // List, side by side or month: the month reads another range, so it reads again.
  function pick(name) {
    const was = span().key;
    lastMode = name;
    const now = span().key;
    if (lastEvents.has(now)) shown = lastEvents.get(now);
    repaint();
    if (now !== was) load();
  }
  if (lastEvents.has(span().key)) paintEvents(lastEvents.get(span().key));
  let stopPeople = () => {};
  return {
    title: 'Calendar',
    icon: 'calendar',
    wide: true,
    sections: [actions, legend, trouble, body],
    start: () => {
      stopPeople = onPeopleLoaded(repaint);
      loadPeople().catch(() => {});
      // The family view's code fetched alongside the events.
      const family = loadFamilyView().catch(() => { familyFailed = true; });
      // The week's meals, where this house plans them; quietly none otherwise.
      if (meals && api?.mealWeek) {
        api.mealWeek(isoDay(new Date()), 14).then((week) => {
          mealDays = week?.available === false ? new Map() : mealsByDay(week);
          if (mealDays.size) repaint();
        }, () => {});
      }
      return Promise.all([load(), family]).then(repaint);
    },
    paint: () => {},
    destroy: () => {
      gone = true;
      stopView?.();
      stopPeople();
    },
  };
}
