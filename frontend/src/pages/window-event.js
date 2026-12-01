/**
 * One calendar event, added or changed from the window's calendar sheet
 * (pages/window-house.js) — through Home Assistant's own calendars, nothing kept
 * here (api/ha_data.py, core/calendar_edit.py).
 *
 * Touch first, and light: a wall has no keyboard and the desk is a Pi 3, so the
 * when is chips that step (a day, a quarter hour) rather than the browser's date
 * and time pickers, the words are typed on the runtime's own keyboard (the
 * shopping list's), and the sheet is the same frosted frame and rows as every
 * other window sheet — no blur of its own, no animation.
 *
 * A repeating event is changed one occurrence at a time: Home Assistant's
 * update and delete take the occurrence, and "this and the rest" is not
 * something every calendar that edits agrees on. The sheet says so.
 */

import { el, NAME, setText } from '../core/dom.js';
import { formatTime } from '../core/format.js';
import { closeKeyboard, openKeyboardFor } from '../core/keyboard.js';
import { chip, chips, confirmChip, label, row, rowLevel, rowName, rows, switchButton } from './window-parts.js';
import { formatLocale } from '../core/i18n.js';

const HOUR_MS = 3600_000;
const STEP_MINUTES = 15;
const DATE_ONLY = /^\d{4}-\d\d-\d\d$/;

const pad = (n) => String(n).padStart(2, '0');

/** "2026-07-31", in this screen's own day. */
export function localDate(d) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** "2026-07-31T09:00:00-07:00": the screen's wall time with its offset, so
 *  Home Assistant stores the time somebody here meant. */
export function localIso(d) {
  const offset = -d.getTimezoneOffset();
  const sign = offset >= 0 ? '+' : '-';
  const abs = Math.abs(offset);
  return `${localDate(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}:00${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`;
}

/** A start or end as Home Assistant gave it: a bare date is that day at midnight here. */
function parseWhen(raw) {
  if (typeof raw !== 'string' || !raw) return null;
  const d = DATE_ONLY.test(raw) ? new Date(`${raw}T00:00:00`) : new Date(raw);
  return Number.isNaN(d.getTime()) ? null : d;
}

const midnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
/** A day on, by the calendar rather than by 24 hours: a clock change is not a day. */
const addDays = (d, days) => {
  const next = new Date(d);
  next.setDate(next.getDate() + days);
  return next;
};
const addMinutes = (d, minutes) => new Date(d.getTime() + minutes * 60_000);

/** What the sheet edits: a new event at the next whole hour, or the event as it is. */
export function draftFor(event = null, now = new Date()) {
  if (!event) {
    const start = new Date(now);
    start.setMinutes(0, 0, 0);
    start.setHours(start.getHours() + 1);
    return { summary: '', allDay: false, start, end: new Date(start.getTime() + HOUR_MS), location: '', description: '' };
  }
  const allDay = typeof event.start === 'string' && DATE_ONLY.test(event.start);
  const start = parseWhen(event.start) ?? midnight(now);
  const end = parseWhen(event.end);
  return {
    summary: String(event.summary ?? ''),
    allDay,
    start,
    end: end && end > start ? end : allDay ? addDays(start, 1) : new Date(start.getTime() + HOUR_MS),
    location: String(event.location ?? ''),
    description: String(event.description ?? ''),
  };
}

/** Moves, each keeping the event possible: an end is never at or before its start. */
export function shiftDay(draft, days) {
  return { ...draft, start: addDays(draft.start, days), end: addDays(draft.end, days) };
}

/** The start moves and the end with it: the length is what was meant. */
export function shiftStart(draft, minutes) {
  return { ...draft, start: addMinutes(draft.start, minutes), end: addMinutes(draft.end, minutes) };
}

export function shiftEnd(draft, amount) {
  if (draft.allDay) {
    const end = addDays(draft.end, amount);
    return end > draft.start ? { ...draft, end } : draft;
  }
  const end = addMinutes(draft.end, amount);
  return end - draft.start >= STEP_MINUTES * 60_000 ? { ...draft, end } : draft;
}

/** All day keeps the day; timed again starts at the next hour that day, or nine. */
export function setAllDay(draft, allDay, now = new Date()) {
  if (allDay === draft.allDay) return draft;
  const day = midnight(draft.start);
  if (allDay) return { ...draft, allDay, start: day, end: addDays(day, 1) };
  const today = day.getTime() === midnight(now).getTime();
  const start = today ? draftFor(null, now).start : new Date(day.getFullYear(), day.getMonth(), day.getDate(), 9);
  return { ...draft, allDay, start, end: new Date(start.getTime() + HOUR_MS) };
}

/** What the server is sent (api/ha_data.py): dates for all day, the end exclusive. */
export function payloadFor(draft, entityId, event = null) {
  const body = {
    entity_id: entityId,
    summary: draft.summary.trim(),
    all_day: draft.allDay,
    start: draft.allDay ? localDate(draft.start) : localIso(draft.start),
    end: draft.allDay ? localDate(draft.end) : localIso(draft.end),
    description: draft.description.trim(),
    location: draft.location.trim(),
  };
  if (event) Object.assign(body, { uid: event.uid, recurrence_id: event.recurrence_id ?? null });
  return body;
}

const dayText = (d) => d.toLocaleDateString(formatLocale(), { weekday: 'short', day: 'numeric', month: 'short' });

/** A repeating event: one with a rule, or one occurrence of one. */
export const isRepeating = (event) => Boolean(event?.rrule || event?.recurrence_id);

/**
 * The event sheet, as a built window sheet (window-open.js `openBuilt`).
 *
 * @param {object} options
 * @param {object} options.api        the runtime's REST calls (runtime/api.js)
 * @param {string[]} options.calendars where a new event may go (those offering create)
 * @param {object|null} options.event the event to change, with its `entity_id` and `uid`; null for a new one
 * @param {string[]} options.rights   what may be done to the event's calendar ('update', 'delete')
 * @param {(id: string) => string} options.nameOf a calendar's name
 * @param {() => void} options.onDone back to the calendar, which reads it again
 */
export function eventSheet({ api, calendars = [], event = null, rights = [], nameOf = (id) => id, onDone = () => {}, now = new Date() }) {
  let draft = draftFor(event, now);
  let calendar = event?.entity_id ?? calendars[0] ?? null;
  let busy = false;
  const canSave = event ? rights.includes('update') : Boolean(calendar);

  const field = (value, placeholder, aria, onInput) => {
    const input = el('input', {
      class: ['hd-input', 'hd-win__field'],
      attrs: { type: 'text', placeholder, 'aria-label': aria, maxlength: '255', ...NAME },
    });
    input.value = value;
    input.disabled = !canSave;
    input.addEventListener('input', () => onInput(input.value));
    // A wall has no other keyboard (core/keyboard.js); a phone raises its own.
    input.addEventListener('focus', () => openKeyboardFor(input, { label: aria }));
    return input;
  };

  const save = chip(event ? 'Save' : 'Add', () => form.requestSubmit(), { solid: true });
  const status = el('p', { class: 'hd-win__event-status', attrs: { role: 'status' } });
  const title = field(draft.summary, 'What is it?', 'Event', (v) => { draft.summary = v; paintSave(); });
  const where = field(draft.location, 'Where (optional)', 'Where', (v) => { draft.location = v; });
  const notes = field(draft.description, 'Notes (optional)', 'Notes', (v) => { draft.description = v; });

  const paintSave = () => { save.disabled = busy || !canSave || !draft.summary.trim() || !calendar; };

  // Which calendar: chips for a new event when there is a choice; an event
  // stays on its own (moving one is a delete and an add, which HA does not do).
  const choice = chips([]);
  const paintChoice = () => choice.replaceChildren(...calendars.map((id) =>
    chip(nameOf(id), () => { calendar = id; paintChoice(); paintSave(); }, { solid: id === calendar })));

  const allDay = switchButton('All day', () => { if (canSave) { draft = setAllDay(draft, !draft.allDay, now); paintWhen(); } });
  const stepRow = (name, onLess, onMore, lessLabel, moreLabel) => {
    const value = rowLevel();
    const node = row([rowName(name), value,
      chip('−', onLess, { label: lessLabel }), chip('+', onMore, { label: moreLabel })], ['hd-win__row--solo', 'hd-win__row--step']);
    return { node, value };
  };
  const move = (next) => { if (canSave) { draft = next; paintWhen(); } };
  const day = stepRow('Day', () => move(shiftDay(draft, -1)), () => move(shiftDay(draft, 1)), 'A day earlier', 'A day later');
  const starts = stepRow('Starts', () => move(shiftStart(draft, -STEP_MINUTES)), () => move(shiftStart(draft, STEP_MINUTES)),
    'Start earlier', 'Start later');
  const ends = stepRow('Ends', () => move(shiftEnd(draft, draft.allDay ? -1 : -STEP_MINUTES)),
    () => move(shiftEnd(draft, draft.allDay ? 1 : STEP_MINUTES)), 'End earlier', 'End later');

  function paintWhen() {
    allDay.classList.toggle('is-on', draft.allDay);
    allDay.setAttribute('aria-pressed', String(draft.allDay));
    setText(day.value, dayText(draft.start));
    starts.node.hidden = draft.allDay;
    setText(starts.value, formatTime(draft.start));
    if (draft.allDay) {
      // HA's end is the day after; a person means the last day.
      setText(ends.value, dayText(addDays(draft.end, -1)));
    } else {
      const sameDay = midnight(draft.end).getTime() === midnight(draft.start).getTime();
      setText(ends.value, sameDay ? formatTime(draft.end) : `${dayText(draft.end)}, ${formatTime(draft.end)}`);
    }
  }

  async function submit(submitEvent) {
    submitEvent.preventDefault();
    if (busy || save.disabled) return;
    busy = true;
    paintSave();
    setText(status, event ? 'Saving…' : 'Adding…');
    try {
      const body = payloadFor(draft, calendar, event);
      await (event ? api.updateCalendarEvent(body) : api.createCalendarEvent(body));
      closeKeyboard();
      onDone();
    } catch (error) {
      busy = false;
      paintSave();
      setText(status, error?.message || 'That did not go through');
    }
  }

  async function remove() {
    if (busy) return;
    busy = true;
    paintSave();
    setText(status, 'Deleting…');
    try {
      await api.deleteCalendarEvent({ entity_id: event.entity_id, uid: event.uid, recurrence_id: event.recurrence_id ?? null });
      onDone();
    } catch (error) {
      busy = false;
      paintSave();
      setText(status, error?.message || 'That did not go through');
    }
  }

  const repeating = isRepeating(event);
  const canDelete = Boolean(event) && rights.includes('delete');
  const form = el('form', {
    class: 'hd-win__event',
    attrs: { novalidate: '' },
    children: [
      title,
      !event && calendars.length > 1 ? label('Calendar') : null,
      !event && calendars.length > 1 ? choice : null,
      event ? el('p', { class: 'hd-win__event-note', text: nameOf(event.entity_id), attrs: { ...NAME } }) : null,
      rows([row([rowName('All day'), allDay], ['hd-win__row--solo']), day.node, starts.node, ends.node]),
      where,
      notes,
      repeating ? el('p', {
        class: 'hd-win__event-note',
        text: 'This repeats. Changes here are to this one only; the series is changed in Home Assistant.',
      }) : null,
      !canSave ? el('p', { class: 'hd-win__event-note', text: 'This calendar can be read here, not changed.' }) : null,
      status,
      chips([
        canSave ? save : null,
        canDelete ? confirmChip(repeating ? 'Delete this one' : 'Delete', 'Tap again to delete', remove) : null,
      ]),
    ].filter(Boolean),
    on: { submit },
  });

  paintChoice();
  paintWhen();
  paintSave();
  return {
    title: event ? 'Event' : 'New event',
    icon: 'calendar',
    wide: true,
    sections: [form],
    paint: () => {},
    destroy: () => closeKeyboard(),
  };
}
