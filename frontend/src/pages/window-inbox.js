/**
 * The household inbox on a wall (the house menu; backend api/inbox_wall.py).
 *
 * In a house that turned it on (Inbox settings → Approve on wall screens),
 * a wall lists what the inbox's reader proposed and nobody has decided yet.
 * A grown-up taps the ones they mean, then Approve or Decline, and types
 * their PIN on the keypad: one PIN for the lot, checked by the server and
 * never here.
 *
 * Editing (#136): with one proposal chosen, Edit opens it as the calendar's
 * own event sheet would (window-event.js: the words on the runtime's
 * keyboard, the day and the time as chips that step), then "Approve with
 * changes" asks for the PIN. An edit is an approval with edits, as on a
 * phone: the server checks the same PIN and the same permissions, and
 * nothing is changed and left waiting. Which calendar or list it goes to is
 * the phone's and the admin's to change.
 *
 * The rows are the chore chart's (a tick and two lines), and the keypad is
 * its PIN pad: one look for "a grown-up says yes" on every wall.
 */

import { el, NAME, setText } from '../core/dom.js';
import { formatTime, isolate } from '../core/format.js';
import { formatLocale, t } from '../core/i18n.js';
import { closeKeyboard, openKeyboardFor } from '../core/keyboard.js';
import { getJson, postJson } from '../runtime/api.js';
import { chartParts } from './window-chores.js';
import { draftFor, eventFrame, localDate, localIso, setAllDay, shiftDay, shiftEnd, shiftStart } from './window-event.js';
import { chip, chips, label, row, rowLevel, rowName, rows, switchButton } from './window-parts.js';

const REFRESH_MS = 60_000;

/** The server's endpoints, as the sheet and the menu use them. */
export const inboxWallIo = {
  list: () => getJson('/api/wall-inbox'),
  decide: (action, pin, proposals, edits = null) =>
    postJson('/api/wall-inbox/decide', { action, pin, proposals, ...(edits ? { edits } : {}) }),
};

/** The meal slots a wall offers (mealie/mealplan.py SLOTS, the everyday ones). */
export const MEAL_SLOTS = ['breakfast', 'lunch', 'dinner', 'side'];
const STEP_MINUTES = 15;

/** What a wall edits of a proposal: its words, and its when (an event's as the event sheet's draft). */
export function editDraft(proposal) {
  const draft = { kind: proposal.kind, title: String(proposal.title ?? ''), location: String(proposal.location ?? '') };
  if (proposal.kind === 'event') {
    draft.when = draftFor({ summary: proposal.title, start: proposal.all_day ? String(proposal.start).slice(0, 10) : proposal.start, end: proposal.all_day ? String(proposal.end).slice(0, 10) : proposal.end });
  } else if (proposal.kind === 'todo') {
    draft.due = proposal.due ? String(proposal.due).slice(0, 10) : '';
  } else {
    draft.date = String(proposal.date ?? '').slice(0, 10);
    draft.slot = proposal.slot ?? 'dinner';
  }
  return draft;
}

/** Only what changed, as the server takes it (inbox/decide.py EDITABLE); null when nothing did. */
export function editsFor(proposal, draft) {
  const out = {};
  const title = draft.title.trim();
  if (title !== String(proposal.title ?? '')) out.title = title;
  if (draft.kind === 'event') {
    const { when } = draft;
    const start = when.allDay ? localDate(when.start) : localIso(when.start);
    const end = when.allDay ? localDate(when.end) : localIso(when.end);
    const before = editDraft(proposal).when;
    if (when.allDay !== before.allDay || when.start.getTime() !== before.start.getTime()
      || when.end.getTime() !== before.end.getTime()) Object.assign(out, { start, end, all_day: when.allDay });
    if (draft.location.trim() !== String(proposal.location ?? '')) out.location = draft.location.trim();
  } else if (draft.kind === 'todo') {
    if (draft.due !== String(proposal.due ?? '').slice(0, 10)) out.due = draft.due;
  } else {
    if (draft.date !== String(proposal.date ?? '').slice(0, 10)) out.date = draft.date;
    if (draft.slot !== proposal.slot) out.slot = draft.slot;
  }
  return Object.keys(out).length ? out : null;
}


const dayWords = (date) => date.toLocaleDateString(formatLocale(), { weekday: 'short', month: 'short', day: 'numeric' });
/** A plain day ("2026-03-12") as that day here, not midnight somewhere else. */
const plainDay = (text) => {
  const [y, m, d] = String(text).slice(0, 10).split('-').map(Number);
  return new Date(y, (m || 1) - 1, d || 1);
};
/** "2026-03-12", `days` on by the calendar. */
const dayAfter = (text, days) => {
  const d = plainDay(text);
  d.setDate(d.getDate() + days);
  return localDate(d);
};

/** What a proposal's second line says: what it is, when, where. */
export function proposalWords(proposal) {
  const parts = [t(`inboxWall.kind.${proposal.kind}`)];
  if (proposal.kind === 'event' && proposal.start) {
    if (proposal.all_day) parts.push(dayWords(plainDay(proposal.start)));
    else {
      const start = new Date(proposal.start);
      if (!Number.isNaN(start.getTime())) parts.push(`${dayWords(start)} ${formatTime(start)}`);
    }
    if (proposal.repeat) parts.push(proposal.repeat);
    if (proposal.location) parts.push(isolate(proposal.location));
  } else if (proposal.kind === 'todo' && proposal.due) {
    parts.push(t('inboxWall.due', { day: dayWords(plainDay(proposal.due)) }));
  } else if (proposal.kind === 'meal' && proposal.date) {
    parts.push(dayWords(plainDay(proposal.date)));
  }
  return parts.filter(Boolean).join(' · ');
}

const keyOf = (item, proposal) => `${item.id}/${proposal.id}`;

/**
 * The sheet. `io` is the server (inboxWallIo, or a test's stand-in); `say`
 * puts a short line on the glass; `onCount` tells the menu how many wait.
 */
export function inboxSheet(io = inboxWallIo, { say = () => {}, onCount = () => {} } = {}) {
  let view = null;
  let asking = null; // { action, digits, edits? } while the PIN pad is open
  let editing = null; // { item, proposal, draft } while one proposal is edited
  let gone = false;
  let timer = null;
  const chosen = new Set();

  const body = chartParts.body();
  const root = el('div', { class: 'hd-inboxwall', children: [body] });

  const everything = () => (view?.items ?? []).flatMap((item) => item.proposals.map((p) => keyOf(item, p)));

  const take = (next) => {
    if (gone || !next) return;
    view = next;
    const still = new Set(everything());
    for (const key of [...chosen]) if (!still.has(key)) chosen.delete(key);
    onCount(view.enabled ? view.count ?? 0 : null);
    draw();
  };

  const load = async () => {
    try {
      take(await io.list());
    } catch {
      if (!view && !gone) body.replaceChildren(chartParts.empty(t('inboxWall.noAnswer')));
    }
  };

  function proposalRow(item, proposal) {
    const key = keyOf(item, proposal);
    const on = chosen.has(key);
    const words = proposal.error ? `${proposalWords(proposal)} · ${proposal.error}` : proposalWords(proposal);
    const node = chartParts.row({ on, name: proposal.title, words });
    node.addEventListener('click', () => {
      if (chosen.has(key)) chosen.delete(key);
      else chosen.add(key);
      draw();
    });
    return node;
  }

  const picked = () => (view?.items ?? []).flatMap((item) => item.proposals
    .filter((p) => chosen.has(keyOf(item, p)))
    .map((p) => ({ item: item.id, proposal: p.id })));

  function send() {
    const { action, digits, edits = null, only = null } = asking;
    if (digits.length < 4) return say(t('inboxWall.pinShort'));
    root.querySelector('.hd-chores__pin')?.classList.add('is-pending');
    const list = only ?? picked();
    (edits ? io.decide(action, digits, list, edits) : io.decide(action, digits, list)).then((next) => {
      asking = null;
      // An edit the server could not add stays open, to be put right.
      if (!next.failed?.length) editing = null;
      chosen.clear();
      take(next);
      if (gone) return;
      if (next.failed?.length) say(next.failed[0].error || t('inboxWall.failed'));
      else say(t(action === 'approve' ? 'inboxWall.approved' : 'inboxWall.declined', { count: next.done ?? 0, name: isolate(next.by ?? '') }));
    }, (error) => {
      if (gone) return;
      // A wrong PIN keeps the pad, emptied; anything else closes it.
      asking = error?.code === 'pin_wrong' ? { action, digits: '', edits, only } : null;
      say(error?.message && error.status < 500 ? error.message : t('inboxWall.failed'));
      draw();
    });
  }

  /** A grown-up's PIN, typed here, checked by the server. */
  function pinPad() {
    const count = asking.only?.length ?? picked().length;
    const shown = chartParts.pinDots();
    const press = (key) => {
      if (key === 'back') asking.digits = asking.digits.slice(0, -1);
      else if (asking.digits.length < 12) asking.digits += key;
      shown.textContent = '•'.repeat(asking.digits.length) || ' ';
    };
    const okWords = t(asking.action === 'approve' ? 'inboxWall.approve' : 'inboxWall.decline');
    const title = asking.edits ? t('inboxWall.pinEdit') : t(asking.action === 'approve' ? 'inboxWall.pinApprove' : 'inboxWall.pinDecline', { count });
    const keys = ['1', '2', '3', '4', '5', '6', '7', '8', '9', 'back', '0', 'ok'].map((key) => {
      if (key === 'back') return chip(null, () => press('back'), { iconName: 'backspace', label: t('inboxWall.delete') });
      if (key === 'ok') return chip(okWords, send, { solid: true });
      return chip(key, () => press(key));
    });
    return chartParts.pin({
      title,
      dots: shown,
      keys,
      cancel: chip(t('inboxWall.cancel'), () => { asking = null; draw(); }),
    });
  }

  /** One proposal, changed before it is approved: its words, its day and time. */
  function editor() {
    const { item, proposal, draft } = editing;
    const field = (value, aria, onInput) => {
      const input = el('input', {
        class: ['hd-input', 'hd-win__field'],
        attrs: { type: 'text', 'aria-label': aria, placeholder: aria, maxlength: '200', ...NAME },
      });
      input.value = value;
      input.addEventListener('input', () => onInput(input.value));
      // A wall has no other keyboard (core/keyboard.js); a phone raises its own.
      input.addEventListener('focus', () => openKeyboardFor(input, { label: aria }));
      return input;
    };
    const stepRow = (name, onLess, onMore) => {
      const value = rowLevel();
      const node = row([rowName(name), value,
        chip('−', onLess, { label: t('inboxWall.edit.earlier', { what: name }) }),
        chip('+', onMore, { label: t('inboxWall.edit.later', { what: name }) })], ['hd-win__row--solo', 'hd-win__row--step']);
      return { node, value };
    };
    const save = chip(t('inboxWall.edit.approve'), () => {
      if (!draft.title.trim()) return say(t('inboxWall.edit.needsTitle'));
      closeKeyboard();
      asking = { action: 'approve', digits: '', edits: editsFor(proposal, draft) ?? {}, only: [{ item: item.id, proposal: proposal.id }] };
      draw();
    }, { solid: true });
    const parts = [label(t('inboxWall.edit.title', { kind: t(`inboxWall.kind.${proposal.kind}`) })),
      field(draft.title, t('inboxWall.edit.what'), (v) => { draft.title = v; })];
    if (draft.kind === 'event') {
      const move = (next) => { draft.when = next; paint(); };
      const allDay = switchButton(t('inboxWall.edit.allDay'), () => move(setAllDay(draft.when, !draft.when.allDay)));
      const day = stepRow(t('inboxWall.edit.day'), () => move(shiftDay(draft.when, -1)), () => move(shiftDay(draft.when, 1)));
      const starts = stepRow(t('inboxWall.edit.starts'), () => move(shiftStart(draft.when, -STEP_MINUTES)), () => move(shiftStart(draft.when, STEP_MINUTES)));
      const ends = stepRow(t('inboxWall.edit.ends'), () => move(shiftEnd(draft.when, draft.when.allDay ? -1 : -STEP_MINUTES)),
        () => move(shiftEnd(draft.when, draft.when.allDay ? 1 : STEP_MINUTES)));
      const paint = () => {
        const { when } = draft;
        allDay.classList.toggle('is-on', when.allDay);
        allDay.setAttribute('aria-pressed', String(when.allDay));
        setText(day.value, dayWords(when.start));
        starts.node.hidden = when.allDay;
        setText(starts.value, formatTime(when.start));
        if (when.allDay) {
          const last = new Date(when.end);
          last.setDate(last.getDate() - 1);
          setText(ends.value, dayWords(last));
        } else setText(ends.value, formatTime(when.end));
      };
      paint();
      parts.push(rows([row([rowName(t('inboxWall.edit.allDay')), allDay], ['hd-win__row--solo']), day.node, starts.node, ends.node]),
        field(draft.location, t('inboxWall.edit.where'), (v) => { draft.location = v; }));
    } else if (draft.kind === 'todo') {
      const due = stepRow(t('inboxWall.edit.due'), () => { if (draft.due) { draft.due = dayAfter(draft.due, -1); paint(); } },
        () => { draft.due = draft.due ? dayAfter(draft.due, 1) : localDate(new Date()); paint(); });
      const clear = chip(t('inboxWall.edit.noDue'), () => { draft.due = ''; paint(); });
      const paint = () => {
        setText(due.value, draft.due ? dayWords(plainDay(draft.due)) : t('inboxWall.edit.none'));
        clear.hidden = !draft.due;
      };
      paint();
      parts.push(rows([due.node]), chips([clear]));
    } else {
      const day = stepRow(t('inboxWall.edit.day'), () => { draft.date = dayAfter(draft.date, -1); paint(); }, () => { draft.date = dayAfter(draft.date, 1); paint(); });
      const slots = chips([]);
      const paint = () => {
        setText(day.value, dayWords(plainDay(draft.date)));
        slots.replaceChildren(...MEAL_SLOTS.map((slot) => {
          const node = chip(t(`inboxWall.slot.${slot}`), () => { draft.slot = slot; paint(); }, { solid: draft.slot === slot });
          node.setAttribute('aria-pressed', String(draft.slot === slot));
          return node;
        }));
      };
      paint();
      parts.push(rows([day.node]), slots);
    }
    parts.push(chips([save, chip(t('inboxWall.cancel'), () => { closeKeyboard(); editing = null; draw(); })]));
    return eventFrame(parts);
  }

  const edit = () => {
    const [one] = picked();
    if (!one || chosen.size !== 1) return say(t('inboxWall.edit.chooseOne'));
    const item = view.items.find((i) => i.id === one.item);
    const proposal = item?.proposals.find((p) => p.id === one.proposal);
    if (!proposal) return;
    editing = { item, proposal, draft: editDraft(proposal) };
    draw();
  };

  const ask = (action) => {
    if (!chosen.size) return say(t('inboxWall.chooseFirst'));
    asking = { action, digits: '' };
    draw();
  };

  function draw() {
    if (!view) return;
    if (!view.enabled) {
      body.replaceChildren(chartParts.empty(t('inboxWall.off')));
      return;
    }
    if (asking) {
      body.replaceChildren(pinPad());
      return;
    }
    if (editing) {
      body.replaceChildren(editor());
      return;
    }
    if (!view.items.length) {
      body.replaceChildren(chartParts.empty(t('inboxWall.empty')));
      return;
    }
    const all = everything();
    const blocks = view.items.flatMap((item) => [
      label(item.by_name
        ? t('inboxWall.from', { title: isolate(item.title || t('inboxWall.untitled')), name: isolate(item.by_name) })
        : item.title || t('inboxWall.untitled')),
      chartParts.list(item.proposals.map((p) => proposalRow(item, p))),
    ]);
    body.replaceChildren(
      el('p', { class: 'hd-inboxwall__hint', text: t('inboxWall.hint') }),
      ...blocks,
      chips([
        chip(chosen.size ? t('inboxWall.approveCount', { count: chosen.size }) : t('inboxWall.approve'), () => ask('approve'), { solid: true }),
        chip(chosen.size ? t('inboxWall.declineCount', { count: chosen.size }) : t('inboxWall.decline'), () => ask('reject')),
        chosen.size === 1 ? chip(t('inboxWall.edit'), edit) : null,
        chosen.size < all.length
          ? chip(t('inboxWall.all'), () => { for (const key of all) chosen.add(key); draw(); })
          : chip(t('inboxWall.none'), () => { chosen.clear(); draw(); }),
      ], 'hd-inboxwall__actions'),
    );
  }

  return {
    title: t('inboxWall.title'),
    icon: 'list',
    wide: true,
    sections: [root],
    start: () => {
      void load();
      timer = setInterval(() => { if (!asking && !editing) void load(); }, REFRESH_MS);
    },
    paint: () => {},
    destroy: () => {
      gone = true;
      if (editing) closeKeyboard();
      clearInterval(timer);
    },
  };
}
