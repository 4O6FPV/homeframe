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
 * Repeats (#129): a new event, or a single one, can be made to repeat
 * (pages/window-event-repeat.js); a repeating one is changed as "this event"
 * or "this and following" (Home Assistant's `recurrence_range`), its rule
 * with it in the second case, and deleted as this one, this and following,
 * or the whole series. How it repeats is said in words at the top.
 */

import { el, NAME, setText } from '../core/dom.js';
import { formatTime } from '../core/format.js';
import { closeKeyboard, openKeyboardFor } from '../core/keyboard.js';
import { chip, chips, confirmChip, label, row, rowLevel, rowName, rows, switchButton } from './window-parts.js';
import { formatLocale, t } from '../core/i18n.js';
import { calendarWords } from '../widgets/calendar-words.js';
import { describeRule, isRepeating, noRepeat, repeatFromRule, ruleFor } from '../widgets/calendar-repeat.js';
import { repeatRows } from './window-event-repeat.js';

/** The editor's words (the calendar catalog), fetched in this screen's language. */
export const eventWords = calendarWords;
export { isRepeating };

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

/**
 * What the server is sent (api/ha_data.py): dates for all day, the end
 * exclusive. `scope` is a repeating event's "one" (this occurrence) or
 * "following" (it and the ones after); `rule` its new RRULE, or undefined to
 * leave the series' as it is.
 */
export function payloadFor(draft, entityId, event = null, { scope = 'one', rule } = {}) {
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
  if (event?.recurrence_id && scope === 'following') body.recurrence_range = 'THISANDFUTURE';
  if (rule !== undefined && (!event?.recurrence_id || scope === 'following')) body.rrule = rule;
  return body;
}

/** The event sheet's frame, for a sheet that edits like it (window-inbox.js:
 *  a proposal changed on a wall). Built here so the class has one maker. */
export function eventFrame(children) {
  return el('div', { class: 'hd-win__event', children });
}

/* A series that is to stop repeating from here: the occurrence alone (a rule
 * of one), since Home Assistant keeps a series' rule when none is sent. */
const STOP = 'FREQ=DAILY;COUNT=1';

const dayText = (d) => d.toLocaleDateString(formatLocale(), { weekday: 'short', day: 'numeric', month: 'short' });

/**
 * The event sheet, as a built window sheet (window-open.js `openBuilt`).
 *
 * @param {object} options
 * @param {object} options.api        the runtime's REST calls (runtime/api.js)
 * @param {string[]} options.calendars where a new event may go (those offering create)
 * @param {object|null} options.event the event to change, with its `entity_id` and `uid`; null for a new one
 * @param {string[]} options.rights   what may be done to the event's calendar ('update', 'delete')
 * @param {(id: string) => string} options.nameOf a calendar's name
 * @param {(id: string) => string[]} options.limitsOf what a calendar cannot do
 *   with a repeat (its `edit_limits`): "following" (no "this and following"),
 *   "repeat" (no new or changed rule). Not offered, rather than refused.
 * @param {() => void} options.onDone back to the calendar, which reads it again
 */
export function eventSheet({
  api, calendars = [], event = null, rights = [], nameOf = (id) => id, limitsOf = () => [], onDone = () => {}, now = new Date(),
}) {
  let draft = draftFor(event, now);
  let calendar = event?.entity_id ?? calendars[0] ?? null;
  let busy = false;
  const canSave = event ? rights.includes('update') : Boolean(calendar);
  const canDelete = Boolean(event) && rights.includes('delete');
  const repeating = isRepeating(event);
  const limited = (what) => Boolean(calendar) && (limitsOf(calendar) ?? []).includes(what);
  // "This and following" where the calendar has it; else a change is to this event.
  const scopes = repeating && event?.recurrence_id && (canSave || canDelete) && !limited('following');
  // A repeating event: "this event" (one) or "this and following".
  let scope = 'one';
  const firstRepeat = event?.rrule ? repeatFromRule(event.rrule, draft.start) : noRepeat(draft.start);
  let repeat = firstRepeat;
  const ruleNow = () => ruleFor(repeat, draft.start, draft.allDay);
  const firstRule = ruleFor(firstRepeat, draft.start, draft.allDay);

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

  const save = chip(event ? t('calendar.event.save') : t('calendar.event.add'), () => form.requestSubmit(), { solid: true });
  const status = el('p', { class: 'hd-win__event-status', attrs: { role: 'status' } });
  const title = field(draft.summary, t('calendar.event.what'), t('calendar.event.whatLabel'), (v) => { draft.summary = v; paintSave(); });
  const where = field(draft.location, t('calendar.event.where'), t('calendar.event.whereLabel'), (v) => { draft.location = v; });
  const notes = field(draft.description, t('calendar.event.notes'), t('calendar.event.notesLabel'), (v) => { draft.description = v; });

  const paintSave = () => { save.disabled = busy || !canSave || !draft.summary.trim() || !calendar; };

  // Which calendar: chips for a new event when there is a choice; an event
  // stays on its own (moving one is a delete and an add, which HA does not do).
  const choice = chips([]);
  const paintChoice = () => choice.replaceChildren(...calendars.map((id) =>
    chip(nameOf(id), () => { calendar = id; paintChoice(); paintSave(); paintWhen(); }, { solid: id === calendar })));

  const allDay = switchButton(t('calendar.allDay'), () => { if (canSave) { draft = setAllDay(draft, !draft.allDay, now); paintWhen(); } });
  const stepRow = (name, onLess, onMore, lessLabel, moreLabel) => {
    const value = rowLevel();
    const node = row([rowName(name), value,
      chip('−', onLess, { label: lessLabel }), chip('+', onMore, { label: moreLabel })], ['hd-win__row--solo', 'hd-win__row--step']);
    return { node, value };
  };
  const move = (next) => { if (canSave) { draft = next; paintWhen(); } };
  const day = stepRow(t('calendar.event.day'), () => move(shiftDay(draft, -1)), () => move(shiftDay(draft, 1)),
    t('calendar.event.dayEarlier'), t('calendar.event.dayLater'));
  const starts = stepRow(t('calendar.event.starts'), () => move(shiftStart(draft, -STEP_MINUTES)), () => move(shiftStart(draft, STEP_MINUTES)),
    t('calendar.event.startEarlier'), t('calendar.event.startLater'));
  const ends = stepRow(t('calendar.event.ends'), () => move(shiftEnd(draft, draft.allDay ? -1 : -STEP_MINUTES)),
    () => move(shiftEnd(draft, draft.allDay ? 1 : STEP_MINUTES)), t('calendar.event.endEarlier'), t('calendar.event.endLater'));

  // How it repeats: offered for a new event, a single one, and a series' "this and following".
  const repeatPart = repeatRows({
    get: () => repeat,
    set: (next) => { repeat = next; paintWhen(); },
    start: () => draft.start,
    enabled: () => canSave,
  });
  const said = el('p', { class: ['hd-win__event-note', 'hd-win__event-repeats'] });
  const scopeChips = chips([]);
  scopeChips.setAttribute('role', 'group');
  scopeChips.setAttribute('aria-label', t('calendar.event.scope'));
  const scopeLabel = label(t('calendar.event.scope'));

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
    const scopeChip = (name, text) => {
      const node = chip(text, () => { scope = name; paintWhen(); }, { solid: scope === name });
      node.setAttribute('aria-pressed', scope === name ? 'true' : 'false');
      node.disabled = !canSave && !canDelete;
      return node;
    };
    scopeChips.replaceChildren(scopeChip('one', t('calendar.event.scopeOne')), scopeChip('following', t('calendar.event.scopeFollowing')));
    repeatPart.node.hidden = !canSave || limited('repeat') || (Boolean(event?.recurrence_id) && scope === 'one');
    repeatPart.paint();
    const words = describeRule(event?.rrule ?? '', draft.start);
    setText(said, words ? t('calendar.event.repeats', { rule: words }) : '');
    said.hidden = !words;
    paintDelete();
  }

  async function submit(submitEvent) {
    submitEvent.preventDefault();
    if (busy || save.disabled) return;
    busy = true;
    paintSave();
    setText(status, event ? t('calendar.event.saving') : t('calendar.event.adding'));
    try {
      // A rule is sent only when it changed: a series keeps its own otherwise,
      // and one that no longer repeats from here is that occurrence alone.
      const rule = ruleNow();
      // A calendar that takes no repeats from here is sent none (its rows were hidden).
      const sent = limited('repeat') || rule === firstRule ? undefined : rule ?? STOP;
      const body = payloadFor(draft, calendar, event, { scope, rule: sent });
      await (event ? api.updateCalendarEvent(body) : api.createCalendarEvent(body));
      closeKeyboard();
      onDone();
    } catch (error) {
      busy = false;
      paintSave();
      setText(status, error?.message || t('calendar.event.failed'));
    }
  }

  async function remove(range) {
    if (busy) return;
    busy = true;
    paintSave();
    setText(status, t('calendar.event.deleting'));
    try {
      const target = { entity_id: event.entity_id, uid: event.uid, recurrence_id: range === 'all' ? null : event.recurrence_id ?? null };
      if (range === 'following') target.recurrence_range = 'THISANDFUTURE';
      await api.deleteCalendarEvent(target);
      onDone();
    } catch (error) {
      busy = false;
      paintSave();
      setText(status, error?.message || t('calendar.event.failed'));
    }
  }

  const deletes = chips([]);
  function paintDelete() {
    if (!canDelete) return;
    if (!event.recurrence_id) {
      // A single event, or a series read without its occurrences' ids: the event.
      if (!deletes.childElementCount) deletes.replaceChildren(confirmChip(t('calendar.event.delete'), t('calendar.event.confirm'), () => remove('all')));
      return;
    }
    deletes.replaceChildren(
      scope === 'one'
        ? confirmChip(t('calendar.event.deleteOne'), t('calendar.event.confirm'), () => remove('one'))
        : confirmChip(t('calendar.event.deleteFollowing'), t('calendar.event.confirm'), () => remove('following')),
      confirmChip(t('calendar.event.deleteAll'), t('calendar.event.confirm'), () => remove('all')),
    );
  }

  const form = el('form', {
    class: 'hd-win__event',
    attrs: { novalidate: '' },
    children: [
      title,
      !event && calendars.length > 1 ? label(t('calendar.event.calendar')) : null,
      !event && calendars.length > 1 ? choice : null,
      event ? el('p', { class: 'hd-win__event-note', text: nameOf(event.entity_id), attrs: { ...NAME } }) : null,
      said,
      scopes ? scopeLabel : null,
      scopes ? scopeChips : null,
      rows([row([rowName(t('calendar.allDay')), allDay], ['hd-win__row--solo']), day.node, starts.node, ends.node]),
      repeatPart.node,
      where,
      notes,
      !canSave ? el('p', { class: 'hd-win__event-note', text: t('calendar.event.readOnly') }) : null,
      status,
      chips([canSave ? save : null]),
      canDelete ? deletes : null,
    ].filter(Boolean),
    on: { submit },
  });

  paintChoice();
  paintWhen();
  paintSave();
  return {
    title: event ? t('calendar.event.title') : t('calendar.event.new'),
    icon: 'calendar',
    wide: true,
    sections: [form],
    paint: () => {},
    destroy: () => closeKeyboard(),
  };
}
