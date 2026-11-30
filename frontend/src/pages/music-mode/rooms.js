/**
 * Music mode — the rooms: a chip per room that adds or drops it at once, and
 * (in the panel) a row per room in the session with its own level and mute.
 * A room the server reports unavailable stands disabled rather than missing,
 * so the house's shape does not change under a finger.
 */

import { NAME, el } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { createSlider } from '../../core/slider.js';
import { createRoomChip } from '../music/room-chip.js';
import { switchButton } from '../window-parts.js';
import { emptyNote, iconButton, percentReadout, setGlyph } from './parts.js';

/** The chips. `onToggle(room)` decides what a tap means (join/leave, or pick). */
export function createRoomChips({ label = 'Rooms', onToggle }) {
  const root = el('div', { class: 'hd-mm__chips', attrs: { role: 'group', 'aria-label': label } });
  const chips = new Map();

  function paint(rooms, isOn = (room) => room.in) {
    const ids = rooms.map((room) => room.id).join('|');
    if (root.dataset.ids !== ids) {
      root.dataset.ids = ids;
      chips.clear();
      root.replaceChildren(...rooms.map((room) => {
        const chip = createRoomChip({
          key: 'room',
          id: room.id,
          tv: room.tv,
          pressedSays: ', playing here',
          onClick: () => onToggle(chips.get(room.id).room),
        });
        chips.set(room.id, { chip, room });
        return chip.root;
      }));
    }
    for (const room of rooms) {
      const entry = chips.get(room.id);
      entry.room = room;
      entry.chip.paint({ name: room.name, pressed: isOn(room), available: room.available });
    }
  }

  return { root, paint };
}

/** The per-room levels: one row per room in the session. */
export function createRoomLevels({ controller }) {
  const root = el('div', { class: 'hd-mm__levels' });
  const empty = emptyNote('No rooms are playing. Add one above.');
  const rows = new Map();

  function rowFor(room) {
    const pct = percentReadout();
    const slider = createSlider({
      value: room.volume,
      label: `${isolate(room.name)} volume`,
      stream: false,
      onInput: (value) => { pct.textContent = `${Math.round(value)}%`; },
      onCommit: (value) => controller.setVolume(value, room.id),
    });
    slider.root.classList.add('hd-mm__vol');
    const mute = iconButton('volumeHigh', `Mute ${isolate(room.name)}`, () => {
      controller.setMute(!rows.get(room.id).room.muted, room.id);
    }, { className: 'hd-mm__mute' });
    const name = el('span', { class: 'hd-mm__levelname', text: room.name, attrs: { ...NAME } });
    const row = el('div', { class: 'hd-mm__level', children: [name, mute, slider.root, pct] });
    return { row, slider, mute, pct, name, room };
  }

  function paint(rooms) {
    const inRooms = rooms.filter((room) => room.in);
    for (const [id, entry] of rows) {
      if (!inRooms.some((room) => room.id === id)) {
        entry.slider.destroy();
        entry.row.remove();
        rows.delete(id);
      }
    }
    for (const room of inRooms) {
      if (!rows.has(room.id)) rows.set(room.id, rowFor(room));
      const entry = rows.get(room.id);
      entry.room = room;
      entry.slider.setValue(room.volume);
      if (!entry.slider.isDragging()) entry.pct.textContent = `${Math.round(room.volume)}%`;
      setGlyph(entry.mute, room.muted ? 'volumeOff' : 'volumeHigh');
      entry.mute.setAttribute('aria-pressed', String(room.muted));
      entry.mute.setAttribute('aria-label', `${room.muted ? 'Unmute' : 'Mute'} ${isolate(room.name)}`);
      entry.row.classList.toggle('is-muted', room.muted);
      entry.row.classList.toggle('is-off', !room.available);
    }
    // In the session's order, whatever order they joined in.
    const ordered = inRooms.map((room) => rows.get(room.id).row);
    if (ordered.some((row, i) => root.children[i] !== row) || root.children.length !== ordered.length) {
      root.replaceChildren(...ordered);
    }
    if (!ordered.length) root.replaceChildren(empty);
  }

  const destroy = () => {
    for (const entry of rows.values()) entry.slider.destroy();
  };

  return { root, paint, destroy };
}

/**
 * The phone's rooms: every room the house can play in, one row each — its
 * name and what it is doing, its switch (in the music or not), and while it is
 * in, its own mute and level on the row's second line. The whole home's level
 * heads the list. One list, one finger: no chips here and sliders there.
 */
export function createRoomList({ controller }) {
  const allPct = percentReadout();
  const all = createSlider({
    value: 0,
    label: 'Volume, every room',
    stream: false,
    onInput: (value) => { allPct.textContent = `${Math.round(value)}%`; },
    onCommit: (value) => controller.setVolume(value),
  });
  all.root.classList.add('hd-mm__vol');
  const allMute = iconButton('volumeHigh', 'Mute all rooms', () => controller.setMute(!last?.all_muted), { className: 'hd-mm__mute' });
  const allRow = el('div', {
    class: 'hd-mm__roomall',
    children: [el('span', { class: 'hd-mm__roomallname', text: 'Every room' }), el('div', { class: 'hd-mm__roomlevel', children: [allMute, all.root, allPct] })],
  });
  const list = el('ul', { class: 'hd-mm__roomlist', attrs: { 'aria-label': 'Rooms' } });
  const root = el('div', { class: 'hd-mm__roomsbox', children: [allRow, list] });
  const rows = new Map();
  let last = null;

  function rowFor(room) {
    const name = el('b', { class: 'hd-mm__roomname', attrs: { ...NAME } });
    const state = el('small', { class: 'hd-mm__roomstate' });
    const toggle = switchButton('', () => {
      const now = rows.get(room.id).room;
      controller.setRoom(now.id, !now.in);
    });
    toggle.setAttribute('role', 'switch');
    const pct = percentReadout();
    const slider = createSlider({
      value: room.volume,
      label: `${isolate(room.name)} volume`,
      stream: false,
      onInput: (value) => { pct.textContent = `${Math.round(value)}%`; },
      onCommit: (value) => controller.setVolume(value, room.id),
    });
    slider.root.classList.add('hd-mm__vol');
    const mute = iconButton('volumeHigh', `Mute ${isolate(room.name)}`, () => {
      controller.setMute(!rows.get(room.id).room.muted, room.id);
    }, { className: 'hd-mm__mute' });
    const level = el('div', { class: 'hd-mm__roomlevel', children: [mute, slider.root, pct] });
    const head = el('div', { class: 'hd-mm__roomhead', children: [el('span', { class: 'hd-mm__roomtext', children: [name, state] }), toggle] });
    const row = el('li', { class: 'hd-mm__room', dataset: { room: room.id }, children: [head, level] });
    return { row, name, state, toggle, slider, mute, pct, level, room };
  }

  function paint(session) {
    last = session;
    const rooms = session.rooms;
    const inRooms = rooms.filter((room) => room.in);
    all.setValue(session.volume);
    if (!all.isDragging()) allPct.textContent = `${Math.round(session.volume)}%`;
    setGlyph(allMute, session.all_muted ? 'volumeOff' : 'volumeHigh');
    allMute.setAttribute('aria-pressed', String(Boolean(session.all_muted)));
    allMute.setAttribute('aria-label', session.all_muted ? 'Unmute all rooms' : 'Mute all rooms');
    allRow.hidden = !inRooms.length;
    const ids = rooms.map((room) => room.id).join('|');
    if (list.dataset.ids !== ids) {
      list.dataset.ids = ids;
      for (const entry of rows.values()) entry.slider.destroy();
      rows.clear();
      list.replaceChildren(...rooms.map((room) => {
        const entry = rowFor(room);
        rows.set(room.id, entry);
        return entry.row;
      }));
    }
    for (const room of rooms) {
      const entry = rows.get(room.id);
      entry.room = room;
      if (entry.name.textContent !== room.name) entry.name.textContent = room.name;
      const says = !room.available ? 'Unavailable' : room.in ? (room.muted ? 'Muted' : 'Playing here') : 'Not playing';
      if (entry.state.textContent !== says) entry.state.textContent = says;
      entry.toggle.classList.toggle('is-on', room.in);
      entry.toggle.setAttribute('aria-checked', String(room.in));
      entry.toggle.setAttribute('aria-label', `${isolate(room.name)}: ${room.in ? 'playing here' : 'not playing'}`);
      entry.toggle.disabled = !room.available;
      entry.level.hidden = !room.in;
      entry.row.classList.toggle('is-in', room.in);
      entry.row.classList.toggle('is-off', !room.available);
      entry.slider.setValue(room.volume);
      if (!entry.slider.isDragging()) entry.pct.textContent = `${Math.round(room.volume)}%`;
      setGlyph(entry.mute, room.muted ? 'volumeOff' : 'volumeHigh');
      entry.mute.setAttribute('aria-pressed', String(room.muted));
      entry.mute.setAttribute('aria-label', `${room.muted ? 'Unmute' : 'Mute'} ${isolate(room.name)}`);
      entry.row.classList.toggle('is-muted', room.muted);
    }
  }

  const destroy = () => {
    all.destroy();
    for (const entry of rows.values()) entry.slider.destroy();
  };

  return { root, paint, destroy };
}
