/**
 * The Intercom sheet (window-menu.js opens it): everyone, the rooms and the
 * people this screen can call (backend intercom/calls.py `directory`). A room
 * with a tablet is a live call; a room with only a speaker gets a spoken
 * message, and its reply comes back here. A person is called wherever they
 * are: the tablets of the room they are in and their phone, else their phone,
 * else that room's speaker, and the chip says which. A room that is asleep
 * says so, and the Urgent switch above the list rings it anyway.
 *
 * Above them, the calls this screen missed (nobody answered, the caller gave
 * up, or it was not rung in quiet hours): a tap calls back, Clear forgets them.
 * A doorbell nobody took is listed with them (#135); a door is not somebody
 * to call back, so its line is not a button.
 */

import { el, setText } from '../core/dom.js';
import { formatTime, isolate } from '../core/format.js';
import { t } from '../core/i18n.js';
import { setIntercomCall, setIntercomMissed, setIntercomOverview } from '../core/intercom.js';
// The doorbell's words, with whichever of its two parts arrives first.
import '../runtime/doorbell-words.js';
import { chip, chips, label, row, rowLevel, rowName, switchButton } from './window-parts.js';

/** "Live call", "Message", with why not ("asleep", "busy"). Pure. */
export function roomHint(room) {
  if (room.busy) return 'Busy';
  if (room.target === 'everyone') return room.how === 'live' ? t('intercom.hint.everyoneLive') : 'Message to every room';
  const how = (room.kind === 'person' && personHint(room)) || (room.how === 'walkie' ? 'Message to the speaker' : 'Call');
  return room.asleep ? `${how} · asleep` : how;
}

/** How a person is reached now: in a room, on their phone, by a room's
 * speaker; null where the room's own words do. Pure. */
function personHint(room) {
  const where = room.where ? isolate(room.where) : null;
  if (room.via === 'phone') return t('intercom.hint.phone');
  if (!where) return null;
  if (room.how === 'walkie') return t('intercom.hint.speakerIn', { room: where });
  return t('intercom.hint.inRoom', { room: where });
}

/** A missed call's chip: who, when, and that it came in quiet hours. Pure. */
export function missedLine(entry) {
  const name = isolate(entry.from?.name ?? '');
  const time = formatTime(new Date(entry.at_ms));
  if (fromDoor(entry)) return t(entry.why === 'quiet' ? 'doorbell.missed.quiet' : 'doorbell.missed.entry', { place: name, time });
  return t(entry.why === 'quiet' ? 'intercom.missed.quiet' : 'intercom.missed.entry', { name, time });
}

/** A missed ring of the doorbell, as against a missed call. Pure. */
const fromDoor = (entry) => entry?.from?.kind === 'doorbell';

/** A missed doorbell's line: a chip to look at, with nothing to press. */
function doorChip(entry) {
  const c = chip(missedLine(entry), null, { iconName: 'camera' });
  const line = el('span', { class: c.className });
  line.append(...c.childNodes);
  return line;
}

export function intercomSheet(w) {
  const api = w.live.api;
  const body = el('div', { class: 'hd-intercom-sheet' });
  const note = el('p', { class: 'hd-intercom-sheet__note' });
  let urgent = false;
  let rooms = [];
  let missed = [];

  const said = (error) => w.showNote?.(error?.detail?.error ?? error?.message ?? 'That did not go through', 'warning');

  async function call(room) {
    try {
      setIntercomCall(await api.intercomCall(room.target, urgent));
      // Called back: the missed calls have been seen.
      if (missed.length) forget();
      w.closeSheet?.();
    } catch (error) {
      said(error);
    }
  }

  function forget() {
    missed = [];
    setIntercomMissed([]);
    return api.intercomMissedSeen?.()?.catch(() => {});
  }

  function missedSection() {
    if (!missed.length) return [];
    const list = chips([
      ...missed.map((entry) => (fromDoor(entry) ? doorChip(entry)
        : chip(missedLine(entry), () => call({ target: entry.target }), { iconName: 'phone' }))),
      chip(t('intercom.missed.clear'), () => { forget(); paint(); }),
    ], 'hd-intercom-sheet__missed');
    return [label(t('intercom.missed.title')), list];
  }

  function paint() {
    // A screen with no microphone is here for its missed doorbell: no "nobody to call".
    setText(note, rooms.length || missed.length ? '' : 'Nobody to call right now');
    const list = chips(rooms.map((room) => {
      const c = chip(`${isolate(room.name)} · ${roomHint(room)}`, () => call(room), {
        iconName: room.how === 'walkie' ? 'speaker' : room.kind === 'person' ? 'person' : 'phone',
      });
      c.disabled = Boolean(room.busy) || (room.asleep && !urgent);
      return c;
    }), 'hd-intercom-sheet__rooms');
    body.replaceChildren(...missedSection(), ...(rooms.length ? [urgentRow()] : []), label('Call'), list, note);
  }

  /** "Urgent" is a switch on every call, not one more person to call. */
  function urgentRow() {
    const toggle = switchButton(t('intercom.urgent.name'), () => { urgent = !urgent; paint(); });
    toggle.setAttribute('role', 'switch');
    toggle.setAttribute('aria-checked', String(urgent));
    toggle.classList.toggle('is-on', urgent);
    return row([
      el('span', {
        class: 'hd-intercom-sheet__urgent-text',
        children: [rowName(t('intercom.urgent.name')), (() => { const hint = rowLevel(); setText(hint, t('intercom.urgent.hint')); return hint; })()],
      }),
      toggle,
    ], ['hd-intercom-sheet__urgent']);
  }

  return {
    title: 'Intercom',
    icon: 'phone',
    sections: [body],
    paint: () => {},
    start: () => {
      paint();
      api.intercom?.().then((reply) => {
        setIntercomOverview(reply);
        rooms = reply?.rooms ?? [];
        missed = reply?.missed ?? [];
        paint();
      }, said);
    },
  };
}
