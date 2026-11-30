/**
 * The Intercom sheet (window-menu.js opens it): the rooms and phones this
 * screen can call (backend intercom/calls.py `directory`). A room with a
 * tablet or a phone is a live call; a room with only a speaker gets a spoken
 * message, and its reply comes back here. A room that is asleep says so, and
 * "Urgent" rings it anyway.
 */

import { el, setText } from '../core/dom.js';
import { isolate } from '../core/format.js';
import { setIntercomCall, setIntercomOverview } from '../core/intercom.js';
import { chip, chips, label } from './window-parts.js';

/** "Live call", "Message", with why not ("asleep", "busy"). Pure. */
export function roomHint(room) {
  if (room.busy) return 'Busy';
  if (room.target === 'everyone') return 'Message to every room';
  const how = room.how === 'walkie' ? 'Message to the speaker' : 'Call';
  return room.asleep ? `${how} · asleep` : how;
}

export function intercomSheet(w) {
  const api = w.live.api;
  const body = el('div', { class: 'hd-intercom-sheet' });
  const note = el('p', { class: 'hd-intercom-sheet__note' });
  let urgent = false;
  let rooms = [];

  const said = (error) => w.showNote?.(error?.detail?.error ?? error?.message ?? 'That did not go through', 'warning');

  async function call(room) {
    try {
      setIntercomCall(await api.intercomCall(room.target, urgent));
      w.closeSheet?.();
    } catch (error) {
      said(error);
    }
  }

  function paint() {
    setText(note, rooms.length ? '' : 'Nobody to call right now');
    const list = chips(rooms.map((room) => {
      const c = chip(`${isolate(room.name)} · ${roomHint(room)}`, () => call(room), {
        iconName: room.how === 'walkie' ? 'speaker' : 'phone',
      });
      c.disabled = Boolean(room.busy) || (room.asleep && !urgent);
      return c;
    }), 'hd-intercom-sheet__rooms');
    const urgentChip = chip(urgent ? 'Urgent: rings even if asleep' : 'Urgent', () => { urgent = !urgent; paint(); });
    urgentChip.classList.toggle('is-armed', urgent);
    body.replaceChildren(label('Call'), list, note, chips([urgentChip]));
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
        paint();
      }, said);
    },
  };
}
