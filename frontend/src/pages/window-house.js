/**
 * The house menu's own pages, in the window's language: the calendar's next
 * two weeks, the forecast, and where everyone is.
 *
 * They were old board tiles hosted in a wide sheet (2026-10-28): a tile's face
 * fitted to a 600-pixel box, so a fortnight of events sat in small type under
 * an empty header and the forecast filled a third of its sheet. Rows here, the
 * same rows every other sheet uses, sized by the sheet.
 */

import { el } from '../core/dom.js';
import { formatTime, isolate } from '../core/format.js';
import { conditionLabel, weatherIcon } from '../core/weather.js';
import { colourFor, familyView, loadFamilyView } from '../core/calendar-owners.js';
import { loadPeople, onPeopleLoaded, peopleList } from '../core/people.js';
import { eventSheet } from './window-event.js';
import { chip, faceCircle, hasNumber, label, row, rowLevel, rowName, rowOpen, rows, section } from './window-parts.js';
import { formatLocale } from '../core/i18n.js';

const DAY_MS = 86400_000;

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
const midnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());

/** "Today", "Tomorrow", "Friday 30 Oct". */
export function dayName(day, now = new Date()) {
  const diff = Math.round((midnight(day) - midnight(now)) / DAY_MS);
  if (diff === 0) return 'Today';
  if (diff === 1) return 'Tomorrow';
  return day.toLocaleDateString(formatLocale(), { weekday: 'long', day: 'numeric', month: 'short' });
}

/** "Today", "Tomorrow", "Friday": a forecast day, no date. */
export function weekday(day, now = new Date()) {
  const diff = Math.round((midnight(day) - midnight(now)) / DAY_MS);
  return diff === 0 || diff === 1 ? dayName(day, now) : day.toLocaleDateString(formatLocale(), { weekday: 'long' });
}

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
// List or side by side: how this screen last showed its calendar, kept while
// it runs, so the sheet opens the way it was left.
let lastMode = 'list';
/** Show the calendar as a list or side by side from now on (the crawl's family variant). */
export const setCalendarMode = (mode) => { lastMode = mode; };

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
} = {}) {
  const body = el('div', { class: 'hd-win__agenda' });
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
  // A lane toggled, the people or the family view arriving: drawn again from
  // the events in hand. Hoisted: the first paint (from the last answer) may
  // already need it.
  function repaint() {
    if (!gone && shown) paintEvents(shown);
  }
  const done = () => {
    lastEvents.delete(key);
    reopen?.();
  };
  const edit = (event, rights) => open(eventSheet({ api, event, rights, nameOf, onDone: done }));
  const paintEvents = (read) => {
    shown = read;
    const { events = [], editable = {} } = read;
    const family = familyView();
    if (!family && !familyFailed && calendars.length > 1) {
      // Drawn once they are here, so what the board hides never shows first.
      loadFamilyView().then(repaint, () => { familyFailed = true; repaint(); });
      return;
    }
    // A lane shown or hidden (here, or on a calendar tile on this screen) redraws.
    if (family && !stopView) stopView = family.onCalendarView(repaint);
    const fam = family?.sheetFamily({
      calendars, events, people: people(), nameOf, board,
      mode: sideBySide ? { current: lastMode, pick: (name) => { lastMode = name; repaint(); } } : null,
      editable,
      edit: open ? edit : null,
    });
    legend.hidden = !fam?.many;
    legend.replaceChildren(...(fam?.legend ?? []));
    const creatable = calendars.filter((id) => editable[id]?.includes('create'));
    actions.hidden = !creatable.length;
    actions.replaceChildren(...(creatable.length
      ? [chip('Add event', () => open(eventSheet({ api, calendars: creatable, nameOf, onDone: done })), { iconName: 'calendar' })]
      : []));
    if (fam?.body) {
      body.replaceChildren(fam.body);
      return;
    }
    const days = agendaDays(fam ? events.filter((event) => !fam.hidden.has(event?.entity_id)) : events);
    if (!days.length) {
      body.replaceChildren(el('p', { class: 'hd-win__empty', text: 'Nothing in the next two weeks' }));
      return;
    }
    body.replaceChildren(...days.map((d) => el('div', {
      class: 'hd-win__agenda-day',
      children: [label(d.name), rows(d.items.map((item) => {
        // Its lane's color and name (a person's, when the calendar is theirs).
        const lane = fam?.laneOf.get(item.entityId);
        const who = fam?.many && lane ? isolate(lane.name) : null;
        const parts = [
          el('span', { class: 'hd-win__agenda-dot', style: { background: lane?.colour ?? colourFor(item.entityId, item.colour) } }),
          el('span', { class: 'hd-win__agenda-time', text: item.time }),
          rowName(item.summary),
          who ? Object.assign(rowLevel(), { textContent: who }) : null,
        ].filter(Boolean);
        const rights = editable[item.entityId] ?? [];
        // An event opens only where it can be aimed at (its uid) and changed.
        const opens = Boolean(item.event?.uid) && (rights.includes('update') || rights.includes('delete'));
        const said = [isolate(item.summary), item.time, who].filter(Boolean).join(', ');
        return row(opens ? [rowOpen(parts, () => edit(item.event, rights), said)] : parts,
          ['hd-win__row--solo']);
      }))],
    })));
  };
  const load = async () => {
    const now = new Date();
    const end = new Date(now.getTime() + 14 * DAY_MS);
    try {
      const read = editing
        ? await api.getCalendarEditable(calendars, now, end)
        : { events: await api?.getCalendarEvents?.(calendars, now, end) ?? [] };
      lastEvents.set(key, read);
      if (!gone) paintEvents(read);
    } catch {
      if (!gone) body.replaceChildren(el('p', { class: 'hd-win__empty', text: 'The calendar did not answer' }));
    }
  };
  if (lastEvents.has(key)) paintEvents(lastEvents.get(key));
  let stopPeople = () => {};
  return {
    title: 'Calendar',
    icon: 'calendar',
    wide: true,
    sections: [actions, legend, body],
    start: () => {
      stopPeople = onPeopleLoaded(repaint);
      loadPeople().catch(() => {});
      // Several calendars: the family view's code fetched alongside the events.
      const family = calendars.length > 1 ? loadFamilyView().catch(() => { familyFailed = true; }) : null;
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

/** The forecast's days from today on: just after midnight a forecast can still
 *  lead with the day that has ended ("Monday" above "Today", 2026-11-03). */
export function daysFromToday(daily, now = new Date()) {
  return (daily ?? []).filter((d) => midnight(new Date(d.datetime)) >= midnight(now));
}

/** The weather sheet: now, today in a line, then a row a day. */
export function weatherSheet(weatherId, forecast, dayLine) {
  const icon = el('span', { class: 'hd-win__wx-icon' });
  const temp = el('span', { class: 'hd-win__wx-temp' });
  const said = el('span', { class: 'hd-win__wx-said' });
  const today = el('span', { class: 'hd-win__wx-today' });
  const now = el('div', {
    class: 'hd-win__wx-now',
    children: [icon, el('div', { class: 'hd-win__wx-words', children: [el('div', { children: [temp, said] }), today] })],
  });
  const list = rows([]);
  const days = section({ title: 'Next days', children: [list] });
  let last = '';
  const paint = (states) => {
    const s = states?.[weatherId];
    const { daily, hourly } = forecast();
    const key = JSON.stringify([s?.state, s?.attributes?.temperature, daily.length, daily[0]?.datetime, dayLine(daily, hourly)]);
    if (key === last) return;
    last = key;
    days.hidden = !daily.length;
    const known = s && s.state !== 'unavailable' && s.state !== 'unknown';
    icon.replaceChildren(...(known ? [weatherIcon(s.state, { size: 96 })] : []));
    temp.textContent = known && s.attributes?.temperature !== undefined ? `${Math.round(s.attributes.temperature)}°` : '—';
    said.textContent = known ? conditionLabel(s.state) : 'No weather';
    today.textContent = dayLine(daily, hourly);
    list.replaceChildren(...daysFromToday(daily).slice(0, 7).map((d) => {
      const at = new Date(d.datetime);
      const rain = d.precipitation_probability;
      const level = rowLevel();
      level.textContent = [
        rain ? `${Math.round(rain)}% rain` : null,
        hasNumber(d.temperature) ? `${Math.round(d.temperature)}°${hasNumber(d.templow) ? ` / ${Math.round(d.templow)}°` : ''}` : null,
      ].filter(Boolean).join(' · ');
      return row([
        el('span', { class: 'hd-win__agenda-time', text: weekday(at) }),
        el('span', { class: 'hd-win__wx-small', children: [weatherIcon(d.condition, { size: 32 })] }),
        rowName(conditionLabel(d.condition)),
        level,
      ], ['hd-win__row--solo']);
    }));
  };
  return { title: 'Weather', icon: 'weather', wide: true, sections: [now, days], paint };
}

/** "Home since 3:12 PM", "Away", "At Work since 9:02 AM". */
export function whereLine(state, now = new Date()) {
  if (!state || state.state === 'unknown' || state.state === 'unavailable') return 'Not known';
  const since = state.last_changed ? new Date(state.last_changed) : null;
  const when = since && !Number.isNaN(since.getTime())
    ? (now - since < DAY_MS && since.getDate() === now.getDate()
      ? ` since ${formatTime(since)}`
      : ` since ${since.toLocaleDateString(formatLocale(), { weekday: 'short' })}`)
    : '';
  if (state.state === 'home') return `Home${when}`;
  if (state.state === 'not_home') return `Away${when}`;
  return `At ${isolate(state.state)}${when}`;  // a zone's name
}

/** "Home since 8:05 AM · phone 80%": where, and the phone's battery when there is one. */
export function personLine(state, battery, now = new Date()) {
  const where = whereLine(state, now);
  const pct = Number(battery?.state);
  return battery && battery.state !== '' && Number.isFinite(pct) ? `${where} · phone ${Math.round(pct)}%` : where;
}

/** Everyone, a row each: their face, their name, where and since when, their phone's battery. */
export function peopleSection(people, nameOf, faceOf, phoneOf = () => null) {
  const lines = people.map((id) => {
    const face = faceCircle();
    const where = rowLevel();
    const name = rowName();
    return { id, face, where, name, node: row([face, name, where], ['hd-win__row--solo', 'hd-win__row--person']) };
  });
  // Rows straight under the sheet's own "People": a "Family" heading over them said it twice.
  const node = rows(lines.map((l) => l.node));
  const paint = (states) => lines.forEach((l) => {
    const s = states?.[l.id];
    l.name.textContent = nameOf(l.id, s);
    const phone = phoneOf(l.id);
    l.where.textContent = personLine(s, phone ? states?.[phone] : null);
    l.node.classList.toggle('is-home', s?.state === 'home');
    const img = faceOf(l.id, s);
    if (l.face.firstChild !== img) l.face.replaceChildren(img);
  });
  return { node, paint };
}
