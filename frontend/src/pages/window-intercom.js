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
// The intercom's own, the same way.
import { intercomWords, refusalLine } from '../runtime/intercom-words.js';
import { chip, chips, label, row, rowLevel, rowName, switchButton } from './window-parts.js';

/** "Live call", "Message", with why not ("asleep", "busy"). Pure. */
export function roomHint(room) {
  if (room.busy) return t('intercom.hint.busy');
  if (room.target === 'everyone') return t(room.how === 'live' ? 'intercom.hint.everyoneLive' : 'intercom.hint.everyoneMessage');
  const how = (room.kind === 'person' && personHint(room)) || t(room.how === 'walkie' ? 'intercom.hint.message' : 'intercom.hint.call');
  return room.asleep ? t('intercom.hint.asleep', { how }) : how;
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

/**
 * The Frigate event of a missed ring (#212): one with a picture that was
 * going on around the press, a person before anything else, else the
 * nearest. Null when Frigate has none. Pure.
 */
export function eventAt(events, atMs) {
  const near = (events ?? []).filter((e) => {
    if (!e?.id || !e.has_snapshot) return false;
    const start = Number(e.start_time) * 1000;
    const end = e.end_time == null ? Infinity : Number(e.end_time) * 1000;
    return start <= atMs + 30_000 && end >= atMs - 60_000;
  });
  const gap = (e) => Math.abs(Number(e.start_time) * 1000 - atMs);
  near.sort((a, b) => (b.label === 'person') - (a.label === 'person') || gap(a) - gap(b));
  return near[0] ?? null;
}

/** A missed doorbell's line: with the camera it rang with, a chip that opens the picture of that moment; else plain. */
function doorChip(entry, look) {
  const c = chip(missedLine(entry), entry.camera ? () => look(entry) : null, { iconName: 'camera' });
  if (entry.camera) return c;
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

  const said = (error) => w.showNote?.(refusalLine(error), 'warning');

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

  // The picture of a missed ring's moment, under the list (Frigate's snapshot; a plain line without one).
  const picture = el('div', { class: 'hd-intercom-sheet__door-picture' });
  picture.hidden = true;

  async function look(entry) {
    const frigate = w.live.frigate;
    const place = isolate(entry.from?.name ?? '');
    const time = formatTime(new Date(entry.at_ms));
    let found = null;
    try {
      found = eventAt(await frigate?.getEvents?.(entry.camera, 30), entry.at_ms);
    } catch { /* no Frigate: the plain line */ }
    const close = chip(t('doorbell.missed.close'), () => { picture.hidden = true; picture.replaceChildren(); });
    if (!found) {
      picture.replaceChildren(el('p', { text: t('doorbell.missed.none') }), close);
    } else {
      const img = el('img', { class: 'hd-intercom-sheet__door-img', attrs: { alt: t('doorbell.missed.photo', { place, time }), src: frigate.eventSnapshotUrl(found.id) } });
      // Styled here, not in the start-up stylesheet (which is at its budget, #201).
      Object.assign(img.style, { display: 'block', maxWidth: '100%', borderRadius: '.6em', marginBlockEnd: '.6em' });
      picture.replaceChildren(img, close);
    }
    picture.hidden = false;
  }

  function forget() {
    missed = [];
    setIntercomMissed([]);
    return api.intercomMissedSeen?.()?.catch(() => {});
  }

  function missedSection() {
    if (!missed.length) return [];
    const list = chips([
      ...missed.map((entry) => (fromDoor(entry) ? doorChip(entry, look)
        : chip(missedLine(entry), () => call({ target: entry.target }), { iconName: 'phone' }))),
      chip(t('intercom.missed.clear'), () => { forget(); paint(); }),
    ], 'hd-intercom-sheet__missed');
    return [label(t('intercom.missed.title')), list];
  }

  function paint() {
    // A screen with no microphone is here for its missed doorbell: no "nobody to call".
    setText(note, rooms.length || missed.length ? '' : t('intercom.sheet.nobody'));
    const list = chips(rooms.map((room) => {
      const c = chip(`${isolate(room.name)} · ${roomHint(room)}`, () => call(room), {
        iconName: room.how === 'walkie' ? 'speaker' : room.kind === 'person' ? 'person' : 'phone',
      });
      c.disabled = Boolean(room.busy) || (room.asleep && !urgent);
      return c;
    }), 'hd-intercom-sheet__rooms');
    body.replaceChildren(...missedSection(), picture, ...(rooms.length ? [urgentRow()] : []), label(t('intercom.hint.call')), list, note);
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
    title: t('intercom.title'),
    icon: 'phone',
    sections: [body],
    paint: () => {},
    start: () => {
      paint();
      // This screen's language, when it is not here yet.
      intercomWords().then(paint);
      api.intercom?.().then((reply) => {
        setIntercomOverview(reply);
        rooms = reply?.rooms ?? [];
        missed = reply?.missed ?? [];
        paint();
      }, said);
    },
  };
}
