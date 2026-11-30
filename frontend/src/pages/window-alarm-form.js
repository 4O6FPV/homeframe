/**
 * One alarm's form, in the Alarms sheet (window-alarms.js): the time, the
 * days and a label. Nothing else.
 *
 * Everything else an alarm has — whose it is, where it rings, its sound and
 * how it rises, snooze, the wake lights and blinds, skipping when away — is
 * the admin's (Alarms, and its defaults for a new one). A bedside form with
 * all of it was a busy screen to face half asleep (the owner, 2026-11-03), and
 * a screen that sent all of it overwrote what the admin had chosen. So a new
 * alarm sends its time, days and label and the server fills the rest from the
 * defaults (backend alarms/service.py); a changed one sends only what changed.
 *
 * The time is two columns, hours and minutes, each a big up and down button
 * that repeats while held, with the AM/PM pair beside them on a 12-hour house
 * and the four quarter hours as quick picks under the minutes. Every control
 * is a full finger wide and nothing needs a keyboard but the label.
 *
 * The form edits a draft; only Save sends it. A voice alarm (source "voice")
 * follows Home Assistant, which owns it: shown, deletable, not editable.
 */

import { el, icon as iconEl, NAME, setText } from '../core/dom.js';
import { formatTime, isolate } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { chip, chips, confirmChip, label } from './window-parts.js';

export const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const WEEKDAYS = [0, 1, 2, 3, 4];
const EVERY_DAY = [0, 1, 2, 3, 4, 5, 6];
const QUARTERS = [0, 15, 30, 45];
/** Held, a step repeats after this long, then this often. */
const HOLD_MS = 420;
const REPEAT_MS = 110;

/** A new alarm's draft: weekdays at seven. The server fills in the rest. */
export function newDraft() {
  return { id: null, time: '07:00', days: [...WEEKDAYS], label: '', enabled: true };
}

/** A draft from a saved alarm: only what the form edits, copied (the form never edits the cached state). */
export function draftOf(alarm) {
  return {
    id: alarm.id,
    time: alarm.time ?? '07:00',
    days: [...(alarm.days ?? [])],
    label: alarm.label ?? '',
    enabled: alarm.enabled !== false,
    source: alarm.source,
  };
}

const sortedDays = (days) => [...new Set(days ?? [])].filter((d) => d >= 0 && d <= 6).sort((a, b) => a - b);

/**
 * The request body for a draft: time, days and label, and nothing the form
 * does not show. With `before` (the saved alarm) only the fields that changed,
 * so an edit here never undoes one made in the admin; `{}` when nothing did.
 */
export function alarmBody(draft, before = null) {
  const body = {
    time: draft.time,
    days: sortedDays(draft.days),
    label: String(draft.label ?? '').trim(),
  };
  if (!before) return { ...body, enabled: draft.enabled !== false };
  const changed = {};
  if (body.time !== before.time) changed.time = body.time;
  if (body.days.join() !== sortedDays(before.days).join()) changed.days = body.days;
  if (body.label !== String(before.label ?? '').trim()) changed.label = body.label;
  return changed;
}

/** "Weekdays", "Every day", "Once", "Weekends", else the days by name. */
export function daysSummary(days = []) {
  const set = sortedDays(days);
  if (!set.length) return 'Once';
  if (set.length === 7) return 'Every day';
  if (set.join() === WEEKDAYS.join()) return 'Weekdays';
  if (set.join() === '5,6') return 'Weekends';
  return set.map((d) => DAY_NAMES[d]).join(', ');
}

const pad = (n) => String(n).padStart(2, '0');
const parts = (time) => {
  const [hh, mm] = String(time).split(':').map(Number);
  return [Number.isInteger(hh) ? ((hh % 24) + 24) % 24 : 0, Number.isInteger(mm) ? ((mm % 60) + 60) % 60 : 0];
};
const joined = (hh, mm) => `${pad(hh)}:${pad(mm)}`;

/** "HH:MM" moved by `minutes`, round the clock. */
export function shiftTime(time, minutes) {
  const [hh, mm] = parts(time);
  const total = ((((hh * 60 + mm + minutes) % 1440) + 1440) % 1440);
  return joined(Math.floor(total / 60), total % 60);
}

/**
 * The hour column's step: round the clock on a 24-hour house; on a 12-hour
 * one round 12, 1 … 11 inside the same half, as a clock's hour wheel turns
 * (AM and PM are their own buttons).
 */
export function stepHour(time, by, hour12 = true) {
  const [hh, mm] = parts(time);
  if (!hour12) return joined(((hh + by) % 24 + 24) % 24, mm);
  const half = hh >= 12 ? 12 : 0;
  return joined(half + (((hh % 12) + by) % 12 + 12) % 12, mm);
}

/** The minute column's step: round the hour, the hour left as it is. */
export function stepMinute(time, by) {
  const [hh, mm] = parts(time);
  return joined(hh, ((mm + by) % 60 + 60) % 60);
}

/** The same hour in the morning (`pm` false) or the afternoon. */
export function setHalf(time, pm) {
  const [hh, mm] = parts(time);
  return joined((hh % 12) + (pm ? 12 : 0), mm);
}

/** "HH:MM" as this screen prints a time ("6:30 AM", or "06:30" on a 24-hour clock). */
export function timeText(time) {
  const [hh, mm] = parts(time);
  return formatTime(new Date(2000, 0, 1, hh, mm));
}

/** Whether this house writes times on a 12-hour clock (core/format.js setClockFormat). */
export function usesHour12() {
  return !/^0?13/.test(formatTime(new Date(2000, 0, 1, 13, 0)));
}

/**
 * A button that steps once on a tap and keeps stepping while held: the
 * pointer starts it (so a hold repeats), a click without a pointer (a key, a
 * test) steps once, and the click a pointer press ends with is not counted
 * twice.
 */
function holdButton({ iconName, aria, data, onStep }) {
  let hold = null;
  let pointered = false;
  const end = () => {
    clearTimeout(hold);
    clearInterval(hold);
    hold = null;
  };
  const node = el('button', {
    class: 'hd-alarm-form__step',
    attrs: { type: 'button', 'data-control': '', 'aria-label': aria, ...data },
    children: [iconEl(ICONS[iconName])],
    on: {
      pointerdown: (event) => {
        if (event.button > 0) return;
        pointered = true;
        end();
        onStep();
        hold = setTimeout(() => {
          hold = setInterval(onStep, REPEAT_MS);
        }, HOLD_MS);
      },
      pointerup: end,
      pointerleave: end,
      pointercancel: end,
      click: () => {
        if (pointered) {
          pointered = false;
          return;
        }
        onStep();
      },
    },
  });
  return { node, end };
}

/** A chip that is on or off, shown solid when on. */
function toggleChip(text, onClick, data = {}) {
  const node = chip(text, onClick);
  for (const [key, val] of Object.entries(data)) node.dataset[key] = val;
  return node;
}
function setOn(node, on) {
  node.classList.toggle('is-solid', Boolean(on));
  node.setAttribute('aria-pressed', String(Boolean(on)));
}

const toggled = (list, value) => (list.includes(value) ? list.filter((x) => x !== value) : [...list, value]);

/** The time picker: hours and minutes as columns, AM/PM beside them on a 12-hour house. */
function timePicker(draft) {
  const hour12 = usesHour12();
  const holds = [];
  const step = (by, aria, apply) => {
    const button = holdButton({
      iconName: by > 0 ? 'chevronUp' : 'chevronDown',
      aria,
      data: { 'data-step': String(by) },
      onStep: () => {
        draft.time = apply(draft.time, by);
        paint();
      },
    });
    holds.push(button);
    return button.node;
  };
  const hourValue = el('span', { class: 'hd-alarm-form__digits' });
  const minuteValue = el('span', { class: 'hd-alarm-form__digits' });
  const column = (name, up, value, down) => el('div', {
    class: 'hd-alarm-form__col',
    attrs: { 'data-name': name },
    children: [up, value, down],
  });
  const hours = column('time-hour',
    step(1, 'An hour later', (t, by) => stepHour(t, by, hour12)),
    hourValue,
    step(-1, 'An hour earlier', (t, by) => stepHour(t, by, hour12)));
  const minutes = column('time-minute',
    step(1, 'A minute later', stepMinute),
    minuteValue,
    step(-1, 'A minute earlier', stepMinute));

  const half = (text, pm) => {
    const node = chip(text, () => {
      draft.time = setHalf(draft.time, pm);
      paint();
    });
    node.dataset.half = pm ? 'pm' : 'am';
    return node;
  };
  const am = hour12 ? half('AM', false) : null;
  const pm = hour12 ? half('PM', true) : null;
  const quarters = QUARTERS.map((minute) => {
    const node = chip(`:${pad(minute)}`, () => {
      const [hh] = parts(draft.time);
      draft.time = joined(hh, minute);
      paint();
    });
    node.dataset.minute = String(minute);
    return node;
  });

  const root = el('div', {
    class: 'hd-alarm-form__time',
    attrs: { role: 'group', 'aria-label': 'Time' },
    children: [
      el('div', {
        class: 'hd-alarm-form__clock',
        children: [
          hours,
          el('span', { class: 'hd-alarm-form__colon', text: ':' }),
          minutes,
          hour12 ? el('div', { class: 'hd-alarm-form__half', children: [am, pm] }) : null,
        ].filter(Boolean),
      }),
      chips(quarters, 'hd-alarm-form__quarters'),
    ],
  });

  function paint() {
    const [hh, mm] = parts(draft.time);
    setText(hourValue, hour12 ? String(hh % 12 || 12) : pad(hh));
    setText(minuteValue, pad(mm));
    if (am) setOn(am, hh < 12);
    if (pm) setOn(pm, hh >= 12);
    for (const node of quarters) setOn(node, Number(node.dataset.minute) === mm);
    root.setAttribute('aria-label', `Time ${timeText(draft.time)}`);
  }
  paint();
  return { root, stop: () => holds.forEach((hold) => hold.end()) };
}

/**
 * The form. `draft` is edited in place; `onSave(body)`, `onDelete()` and
 * `onCancel()` are the sheet's. `before` is the saved alarm being changed
 * (null for a new one), so Save sends only what changed.
 */
export function alarmForm({ draft, before = null, onSave, onDelete, onCancel }) {
  const root = el('div', { class: 'hd-alarm-form' });
  const voice = draft.source === 'voice';
  let picker = null;

  const remove = draft.id ? confirmChip('Delete', 'Tap again to delete', onDelete) : null;
  remove?.setAttribute('data-delete', '');

  if (voice) {
    // Home Assistant owns it (alarms/voice_bridge.py): said, and deletable.
    const back = chip('Back', onCancel);
    root.classList.add('is-voice');
    root.replaceChildren(
      el('div', { class: 'hd-alarm-form__fixed', text: timeText(draft.time) }),
      el('div', { class: 'hd-alarm-form__note', text: [daysSummary(draft.days), isolate(draft.label)].filter(Boolean).join(' · ') }),
      el('div', {
        class: 'hd-alarm-form__note',
        text: 'Set by voice in Home Assistant. Delete it here, or set it again by voice to change it.',
      }),
      chips([back, remove], 'hd-alarm-form__end'),
    );
    return { root, paint: () => {}, stop: () => {} };
  }

  picker = timePicker(draft);

  const dayChips = DAY_NAMES.map((name, day) => toggleChip(name, () => {
    draft.days = toggled(draft.days, day);
    paintDays();
  }, { day: String(day) }));
  const shortcut = (text, days, key) => toggleChip(text, () => {
    draft.days = [...days];
    paintDays();
  }, { days: key });
  const shortcuts = [shortcut('Weekdays', WEEKDAYS, 'weekdays'), shortcut('Every day', EVERY_DAY, 'every'), shortcut('Once', [], 'once')];
  function paintDays() {
    dayChips.forEach((node, day) => setOn(node, draft.days.includes(day)));
    const summary = daysSummary(draft.days);
    setOn(shortcuts[0], summary === 'Weekdays');
    setOn(shortcuts[1], summary === 'Every day');
    setOn(shortcuts[2], summary === 'Once');
  }
  paintDays();

  const name = el('input', {
    class: 'hd-alarm-form__input',
    attrs: { type: 'text', placeholder: 'Work, gym…', maxlength: '40', 'aria-label': 'Label', enterkeyhint: 'done', ...NAME },
  });
  name.value = draft.label ?? '';
  name.addEventListener('input', () => { draft.label = name.value; });
  name.addEventListener('keydown', (event) => { if (event.key === 'Enter') name.blur(); });

  const save = chip(draft.id ? 'Save' : 'Add alarm', () => onSave(alarmBody(draft, before)), { solid: true });
  save.dataset.save = '';
  const cancel = chip('Cancel', onCancel);

  const group = (title, ...children) => el('div', { class: 'hd-alarm-form__group', children: [label(title), ...children.filter(Boolean)] });
  root.replaceChildren(
    picker.root,
    el('div', {
      class: 'hd-alarm-form__rest',
      children: [
        group('Days', chips(dayChips, 'hd-alarm-form__days'), chips(shortcuts, 'hd-alarm-form__shortcuts')),
        group('Label', name),
        chips([save, cancel, remove], 'hd-alarm-form__end'),
      ],
    }),
  );

  return {
    root,
    paint: paintDays,
    stop: () => picker?.stop(),
  };
}
