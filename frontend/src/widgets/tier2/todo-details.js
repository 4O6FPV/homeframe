/**
 * A task's details, set from the list's sheet (#239): when it is due, how much
 * it matters, and which task it sits under. The same face on a wall's sheet,
 * the window's shopping list and a phone.
 *
 * Only what the list can keep is offered, read from the list's own state:
 * Home Assistant's `supported_features` (a due date 16, a due time 32), and a
 * Homeframe list's `task_fields` and `priorities` (standalone/hub.py). A list
 * with none of them shows no details button at all. The server still checks
 * every change and turns down what the service cannot keep in words
 * (standalone/tasks.py `asked`); those words are said here as they come.
 *
 * Touch first: a wall has no keyboard, so the day and the time move by steps
 * and chips (as the calendar's event sheet does), never typed.
 */

import { el, NAME, setText } from '../../core/dom.js';
import { formatTime } from '../../core/format.js';
import { formatDate, t } from '../../core/i18n.js';
import { ICONS } from '../../core/icons.js';
import { iconButton } from '../../parts/icon-button.js';

const UPDATE_ITEM = 4;
const DUE_DATE = 16;
const DUE_DATETIME = 32;
const PRIORITIES = ['high', 'medium', 'low'];
/** How far one press of the time's − or + moves it. */
export const TIME_STEP_MINUTES = 30;
/** The time a due time starts at when one is first given. */
const FIRST_TIME = '09:00';

/** What a task on this list can be given: `{ due, dueTime, priorities, parent }`. */
export function taskFields(state) {
  const attributes = state?.attributes ?? {};
  const features = Number(attributes.supported_features) || 0;
  const fields = Array.isArray(attributes.task_fields) ? attributes.task_fields : [];
  const writable = (features & UPDATE_ITEM) !== 0;
  const kept = Array.isArray(attributes.priorities) ? attributes.priorities : PRIORITIES;
  return {
    due: writable && (features & DUE_DATE) !== 0,
    dueTime: writable && (features & DUE_DATETIME) !== 0,
    priorities: writable && fields.includes('priority') ? PRIORITIES.filter((p) => kept.includes(p)) : [],
    parent: writable && fields.includes('parent'),
  };
}

/** Has the list any detail to set? */
export function hasDetails(fields) {
  return Boolean(fields?.due || fields?.priorities?.length || fields?.parent);
}

const pad = (n) => String(n).padStart(2, '0');
const isoDay = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
const dayDate = (day) => {
  const [y, m, d] = day.split('-').map(Number);
  return new Date(y, m - 1, d);
};

/** A task as the editor holds it: `day` "2026-12-20" or "", `time` "09:30" or "". */
export function draftOf(item) {
  const due = typeof item?.due === 'string' ? item.due : '';
  let day = '';
  let time = '';
  if (due.length === 10) {
    day = due;
  } else if (due.length > 10) {
    const when = new Date(due);
    if (!Number.isNaN(when.getTime())) {
      day = isoDay(when);
      time = `${pad(when.getHours())}:${pad(when.getMinutes())}`;
    }
  }
  return {
    day,
    time,
    priority: PRIORITIES.includes(item?.priority) ? item.priority : '',
    parent: typeof item?.parent === 'string' ? item.parent : '',
  };
}

/** The day moved by `days`; from today when there was none. */
export function shiftDay(day, days, now = new Date()) {
  const from = day ? dayDate(day) : new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return isoDay(new Date(from.getFullYear(), from.getMonth(), from.getDate() + days));
}

/** The time moved by `minutes`, kept within the day. */
export function shiftTime(time, minutes) {
  const [h, m] = (time || FIRST_TIME).split(':').map(Number);
  const total = Math.min(Math.max(h * 60 + m + minutes, 0), 24 * 60 - TIME_STEP_MINUTES);
  return `${pad(Math.floor(total / 60))}:${pad(total % 60)}`;
}

/**
 * What to send for the change (`/api/ha/todo/update`), only the details that
 * changed and only those the list keeps: Home Assistant's `due_date` or
 * `due_datetime` (null clears), Homeframe's `priority` and `parent` ("" clears).
 * Null when nothing changed.
 */
export function patchFor(draft, first, fields) {
  const patch = {};
  const dueChanged = draft.day !== first.day || (draft.day && draft.time !== first.time);
  if (fields.due && dueChanged) {
    if (!draft.day) patch.due_date = null;
    else if (draft.time && fields.dueTime) patch.due_datetime = `${draft.day}T${draft.time}:00`;
    else patch.due_date = draft.day;
  }
  if (fields.priorities.length && draft.priority !== first.priority) patch.priority = draft.priority;
  if (fields.parent && draft.parent !== first.parent) patch.parent = draft.parent;
  return Object.keys(patch).length ? patch : null;
}

/** The tasks this one could sit under: open ones, not itself, not its own sub-tasks. */
export function parentChoices(item, items) {
  return items.filter((other) => other.uid && other.uid !== item.uid
    && other.status !== 'completed' && other.parent !== item.uid);
}

/** The button at a task's end that opens its details. */
export function detailsButton(item, onOpen) {
  const button = iconButton(t('todo.details.open', { item: item.summary ?? '' }), ICONS.tune, () => onOpen(item));
  button.classList.add('hd-todo__details');
  return button;
}

function dayWords(day, now = new Date()) {
  if (!day) return t('todo.details.noDate');
  const today = isoDay(now);
  if (day === today) return t('todo.details.today');
  if (day === shiftDay(today, 1)) return t('todo.details.tomorrow');
  return formatDate(dayDate(day), { weekday: 'short', month: 'short', day: 'numeric' });
}

function timeWords(time) {
  if (!time) return t('todo.details.noTime');
  const [h, m] = time.split(':').map(Number);
  return formatTime(new Date(2000, 0, 1, h, m));
}

function chip(text, onPress, { on = false, label = null } = {}) {
  const button = el('button', {
    class: ['hd-todo__chip', 'hd-pickchip', on ? 'is-on' : null],
    attrs: { type: 'button', 'aria-pressed': String(on), ...(label ? { 'aria-label': label } : {}) },
    text,
  });
  button.addEventListener('pointerdown', (event) => event.stopPropagation());
  button.addEventListener('click', (event) => {
    event.stopPropagation();
    onPress();
  });
  return button;
}

/** "− Tomorrow +": the value between its two steps. */
function stepper(value, less, more) {
  return el('span', {
    class: 'hd-todo__step',
    children: [less, el('span', { class: 'hd-todo__value', attrs: { 'aria-live': 'polite' }, text: value }), more],
  });
}

function part(name, ...children) {
  return el('div', {
    class: 'hd-todo__part',
    attrs: { role: 'group', 'aria-label': name },
    children: [el('span', { class: 'hd-todo__label', text: name }), ...children],
  });
}

/**
 * The editor for one task, in place of the list. `onDone(changed)` goes back
 * to the list (which reads it again when something changed).
 */
export function taskDetails({ item, items, fields, entityId, api, onDone, now = new Date() }) {
  const first = draftOf(item);
  const draft = { ...first };
  let busy = false;

  const status = el('p', { class: 'hd-todo__status', attrs: { role: 'status' } });
  const body = el('div', { class: 'hd-todo__parts' });
  const save = el('button', {
    class: 'hd-btn hd-btn--primary',
    attrs: { type: 'button' },
    text: t('todo.details.save'),
  });
  const cancel = el('button', { class: 'hd-btn', attrs: { type: 'button' }, text: t('todo.details.cancel') });

  const choices = fields.parent ? parentChoices(item, items) : [];
  const under = fields.parent
    ? el('select', {
      class: 'hd-select hd-todo__parent',
      attrs: { 'aria-label': t('todo.details.parent') },
      children: [
        el('option', { attrs: { value: '' }, text: t('todo.details.noParent') }),
        ...choices.map((other) => el('option', { attrs: { value: other.uid, ...NAME }, text: other.summary ?? '' })),
      ],
    })
    : null;
  if (under) {
    // A parent the list no longer shows (ticked off) stays chosen, by its id.
    if (draft.parent && !choices.some((other) => other.uid === draft.parent)) {
      under.append(el('option', { attrs: { value: draft.parent }, text: t('todo.details.hiddenParent') }));
    }
    under.value = draft.parent;
    under.addEventListener('pointerdown', (event) => event.stopPropagation());
    under.addEventListener('change', (event) => {
      event.stopPropagation();
      draft.parent = under.value;
      paint();
    });
  }

  function paint() {
    const parts = [];
    if (fields.due) {
      const set = (day) => { draft.day = day; if (!day) draft.time = ''; paint(); };
      parts.push(part(
        t('todo.details.due'),
        el('div', {
          class: ['hd-todo__chips', 'hd-pickchips'],
          children: [
            stepper(dayWords(draft.day, now),
              chip('−', () => set(shiftDay(draft.day, -1, now)), { label: t('todo.details.dayEarlier') }),
              chip('+', () => set(shiftDay(draft.day, 1, now)), { label: t('todo.details.dayLater') })),
            chip(t('todo.details.today'), () => set(isoDay(now)), { on: draft.day === isoDay(now) }),
            chip(t('todo.details.tomorrow'), () => set(shiftDay(isoDay(now), 1)), { on: draft.day === shiftDay(isoDay(now), 1) }),
            chip(t('todo.details.noDate'), () => set(''), { on: !draft.day }),
          ],
        }),
      ));
      if (fields.dueTime && draft.day) {
        const setTime = (time) => { draft.time = time; paint(); };
        parts.push(part(
          t('todo.details.time'),
          el('div', {
            class: ['hd-todo__chips', 'hd-pickchips'],
            children: [
              stepper(timeWords(draft.time),
                chip('−', () => setTime(shiftTime(draft.time, draft.time ? -TIME_STEP_MINUTES : 0)), { label: t('todo.details.timeEarlier') }),
                chip('+', () => setTime(shiftTime(draft.time, draft.time ? TIME_STEP_MINUTES : 0)), { label: t('todo.details.timeLater') })),
              chip(t('todo.details.noTime'), () => setTime(''), { on: !draft.time }),
            ],
          }),
        ));
      }
    }
    if (fields.priorities.length) {
      parts.push(part(
        t('todo.details.priority'),
        el('div', {
          class: ['hd-todo__chips', 'hd-pickchips'],
          children: [
            chip(t('todo.details.noPriority'), () => { draft.priority = ''; paint(); }, { on: !draft.priority }),
            ...fields.priorities.map((p) => chip(t(`todo.details.priority.${p}`), () => { draft.priority = p; paint(); }, { on: draft.priority === p })),
          ],
        }),
      ));
    }
    if (under) parts.push(part(t('todo.details.parent'), under));
    body.replaceChildren(...parts);
    save.disabled = busy || !patchFor(draft, first, fields);
    cancel.disabled = busy;
  }

  save.addEventListener('click', async (event) => {
    event.stopPropagation();
    const patch = patchFor(draft, first, fields);
    if (busy || !patch) return;
    busy = true;
    paint();
    setText(status, t('todo.details.saving'));
    try {
      await api.updateTodoItem(entityId, item.uid || item.summary, patch);
      onDone(true);
    } catch (error) {
      busy = false;
      paint();
      // The server's own words: what this list's service cannot keep, said plainly.
      setText(status, error?.message || t('todo.details.failed'));
    }
  });
  cancel.addEventListener('click', (event) => {
    event.stopPropagation();
    onDone(false);
  });

  paint();
  return el('div', {
    class: 'hd-todo__details-sheet',
    attrs: { 'data-task': item.uid ?? '' },
    children: [
      el('h3', { class: 'hd-todo__task', text: item.summary ?? '', attrs: { ...NAME } }),
      body,
      status,
      el('div', { class: 'hd-todo__actions', children: [save, cancel] }),
    ],
  });
}
