/**
 * "Play this sound in rooms" on the wall's player (#265,
 * docs/help/screen-sound-in-rooms.md): this screen's sound on the speakers of
 * the rooms somebody picks, while the picture stays here.
 *
 * It is the screen's sound, not the player's: the server asks the screen's
 * agent for whatever its sound server plays (backend music/screen_sound.py),
 * and nothing here reads, pauses, hides or changes what is playing. This is
 * only the way in: a button in the player's bar, shown where the household
 * turned the feature on and this screen's agent says it can, and a picker of
 * rooms with music mode's own chips.
 *
 * The picker says what the server says: which rooms can be picked and why the
 * others cannot, what happens in the screen's own room, and that the rooms
 * run a second or two behind the picture.
 */

import { el, icon as iconEl } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { t } from '../../core/i18n.js';
import { ICONS } from '../../core/icons.js';
import { createRoomChip } from '../music/room-chip.js';
import '../music/words.js';

/** Why a room cannot be picked: the codes the server sends. */
export const WHY = new Set(['unavailable', 'tv_sound', 'excluded', 'asleep', 'busy', 'own_speakers']);

/** "Kitchen screen's sound": the source's name, from the screen's. */
export function sourceName(name) {
  const text = String(name ?? '').trim();
  return t(/screen|شاشة/i.test(text) ? 'music.screenSound.nameAsIs' : 'music.screenSound.name', { name: isolate(text) });
}

/** The words for a room that cannot be picked. */
export function whyWords(room) {
  return WHY.has(room?.why) ? t(`music.screenSound.why.${room.why}`) : '';
}

/**
 * @param {object} options
 * @param {object} options.api  `screenSoundChoices`, `screenSoundStart`, `screenSoundStop`
 * @param {() => void} [options.wake]  somebody touched it: the player's controls stay up
 * @param {() => void} [options.onOpen]  the picker is opening (the player puts its other sheet away)
 */
export function createSoundRooms({ api, wake = () => {}, onOpen = () => {} } = {}) {
  let choices = null;
  let picked = new Set();
  let busy = false;
  let gone = false;
  const chips = new Map();

  const button = el('button', {
    class: ['hd-watch__btn--rooms', 'hd-watch__btn'],
    attrs: { type: 'button', 'aria-label': t('music.screenSound.open'), 'aria-haspopup': 'dialog', 'aria-expanded': 'false' },
    children: [iconEl(ICONS.speaker, { size: 28 })],
  });
  button.hidden = true;

  const heading = el('h3', { class: 'hd-watch__rooms-title', text: t('music.screenSound.open') });
  const behind = el('p', { class: 'hd-watch__rooms-note', text: t('music.screenSound.behind') });
  const group = el('div', { class: 'hd-watch__rooms-chips', attrs: { role: 'group', 'aria-label': t('music.screenSound.pick') } });
  const reasons = el('ul', { class: 'hd-watch__rooms-why' });
  const own = el('p', { class: 'hd-watch__rooms-note' });
  const status = el('p', { class: 'hd-watch__rooms-status', attrs: { role: 'status' } });
  const action = (key, onPress, extra = '') => {
    const node = el('button', { class: ['hd-watch__rooms-act', extra], attrs: { type: 'button' }, text: t(key) });
    node.addEventListener('click', (event) => { event.stopPropagation(); onPress(); wake(); });
    return node;
  };
  const startBtn = action('music.screenSound.start', () => start(), 'is-primary');
  const stopBtn = action('music.screenSound.stop', () => stop());
  const closeBtn = action('music.screenSound.close', () => close());
  const panel = el('div', {
    class: 'hd-watch__rooms',
    attrs: { role: 'dialog', 'aria-label': t('music.screenSound.open') },
    children: [heading, behind, group, reasons, own, status, el('div', { class: 'hd-watch__rooms-acts', children: [startBtn, stopBtn, closeBtn] })],
  });
  panel.hidden = true;
  panel.addEventListener('click', (event) => { event.stopPropagation(); wake(); });

  const isOpen = () => !panel.hidden;
  const pickable = (room) => !room.why;

  function draw() {
    const rooms = choices?.rooms ?? [];
    const ids = rooms.map((room) => room.id).join('|');
    if (group.dataset.ids !== ids) {
      group.dataset.ids = ids;
      chips.clear();
      group.replaceChildren(...rooms.map((room) => {
        const chip = createRoomChip({
          key: 'room',
          id: room.id,
          onClick: (event) => {
            event.stopPropagation();
            if (picked.has(room.id)) picked.delete(room.id);
            else picked.add(room.id);
            draw();
            wake();
          },
        });
        chips.set(room.id, chip);
        return chip.root;
      }));
    }
    for (const room of rooms) {
      chips.get(room.id).paint({ name: room.name, pressed: picked.has(room.id), available: pickable(room) });
    }
    const out = rooms.filter((room) => !pickable(room));
    reasons.replaceChildren(...out.map((room) => el('li', {
      attrs: { dir: 'auto' },
      text: t('music.screenSound.whyRoom', { room: isolate(room.name), why: whyWords(room) }),
    })));
    reasons.hidden = !out.length;
    const mine = choices?.own_room;
    own.textContent = mine
      ? t(mine.keeps_speakers ? 'music.screenSound.ownKept' : 'music.screenSound.ownMuted', { room: isolate(mine.name) })
      : '';
    own.hidden = !mine;
    const any = rooms.some(pickable);
    if (!any && !status.textContent) status.textContent = t('music.screenSound.none');
    startBtn.disabled = busy || !picked.size;
    stopBtn.hidden = !choices?.on;
    stopBtn.disabled = busy;
    button.dataset.on = String(Boolean(choices?.on));
  }

  function take(next) {
    choices = next?.available ? next : null;
    button.hidden = !choices;
    if (!choices) { close({ refocus: false }); return; }
    const known = new Set(choices.rooms.filter(pickable).map((room) => room.id));
    picked = new Set([...picked].filter((id) => known.has(id)));
    // What already plays is what is picked, until somebody changes it.
    if (choices.on && !picked.size) picked = new Set(choices.rooms.filter((room) => room.in).map((room) => room.id));
    draw();
  }

  /** Ask the server whether this screen can, and what the rooms are. */
  async function load() {
    try {
      const next = await api.screenSoundChoices();
      if (!gone) take(next);
    } catch {
      // Not knowing is not offering it.
      if (!gone && !choices) button.hidden = true;
    }
    return Boolean(choices);
  }

  function playingIn(reply) {
    const names = (reply?.rooms ?? []).filter((room) => room.in).map((room) => isolate(room.name));
    return names.length ? t('music.screenSound.on', { rooms: names.join(', ') }) : '';
  }

  async function start() {
    if (busy || !picked.size) return;
    busy = true;
    status.textContent = t('music.screenSound.starting');
    draw();
    try {
      const reply = await api.screenSoundStart([...picked]);
      status.textContent = playingIn(reply);
    } catch (error) {
      status.textContent = error?.message || t('music.screenSound.failed');
    }
    busy = false;
    await load();
    if (!gone) draw();
  }

  async function stop() {
    if (busy) return;
    busy = true;
    draw();
    try {
      await api.screenSoundStop();
      status.textContent = t('music.screenSound.stopped');
      picked = new Set();
    } catch (error) {
      status.textContent = error?.message || t('music.screenSound.stopFailed');
    }
    busy = false;
    await load();
    if (!gone) draw();
  }

  function open() {
    if (!choices || isOpen()) return;
    onOpen();
    status.textContent = '';
    panel.hidden = false;
    button.setAttribute('aria-expanded', 'true');
    draw();
    (group.querySelector('button:not(:disabled)') ?? closeBtn).focus();
    // The rooms as they are now (somebody may have fallen asleep since).
    load();
    wake();
  }

  function close({ refocus = true } = {}) {
    if (!isOpen()) return;
    const within = panel.contains(document.activeElement);
    panel.hidden = true;
    button.setAttribute('aria-expanded', 'false');
    if (refocus && within) button.focus();
  }

  button.addEventListener('click', (event) => {
    event.stopPropagation();
    if (isOpen()) close();
    else open();
    wake();
  });

  return {
    button,
    panel,
    load,
    open,
    close,
    isOpen,
    destroy() { gone = true; },
  };
}
