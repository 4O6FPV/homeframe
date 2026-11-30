/**
 * The room chip: one room the music plays in, pressed while it is chosen.
 * Built here and only here (component-names.test.js, docs/UI-QUALITY.md "one
 * component set") — the music face's "Play in" row and music mode's rooms
 * both use it, so a room reads and answers the same in both.
 *
 * What a chip can say: its name, pressed (chosen, or playing in the session),
 * "Playing" (the room is playing something of its own), "Unavailable" (the
 * server says it cannot play: the chip stands disabled rather than missing, so
 * the row's shape does not change under a finger), and a TV glyph for a room
 * that is a TV. `key` names the data attribute that carries the id
 * (`data-player` on the face, `data-room` in music mode).
 */

import { NAME, el, icon as iconEl } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';

/**
 * `pressedSays` is what the spoken name adds while pressed, where pressed
 * means more than "chosen" (music mode: ", playing here").
 */
export function createRoomChip({ key, id, tv = false, pressedSays = '', onClick }) {
  const name = el('span', { class: 'hd-roomchip__name', attrs: { ...NAME } });
  const now = el('i', { class: 'hd-roomchip__now', text: 'Playing' });
  const note = el('small', { class: 'hd-roomchip__note' });
  const root = el('button', {
    class: 'hd-roomchip',
    attrs: { type: 'button', [`data-${key}`]: id },
    children: [tv ? iconEl(ICONS.mediaPlayer, { size: 18 }) : null, name, note],
    on: { click: (event) => onClick(event) },
  });

  function paint({ name: text, pressed = false, playing = false, available = true }) {
    if (name.textContent !== text) name.textContent = text;
    root.setAttribute('aria-pressed', String(pressed));
    root.disabled = !available;
    // Only there while true, so the chip's words are its state.
    if (playing && !now.isConnected) name.after(now);
    else if (!playing) now.remove();
    const noteText = available ? '' : 'Unavailable';
    if (note.textContent !== noteText) note.textContent = noteText;
    root.setAttribute('aria-label', [
      isolate(text),
      available ? '' : ', unavailable',
      playing ? ', playing' : '',
      pressed && pressedSays ? pressedSays : '',
    ].join(''));
  }

  return { root, paint };
}

/**
 * The chip beside the rooms that picks all of them ("Whole house", "Every
 * room"): an action rather than a room, so it wears the accent, not the tick.
 */
export function createHouseChip({ text, iconName = null, onClick = null }) {
  return el('button', {
    class: ['hd-roomchip', 'hd-roomchip--house'],
    attrs: { type: 'button' },
    children: [iconName ? iconEl(ICONS[iconName], { size: 18 }) : null, el('span', { text })],
    on: onClick ? { click: onClick } : undefined,
  });
}
