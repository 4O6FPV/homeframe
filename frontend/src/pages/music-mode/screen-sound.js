/**
 * Music mode — a wall screen's sound as the source (#265,
 * docs/help/screen-sound-in-rooms.md). Painted from the session's
 * `screen_sound` block, which is absent (null) until the household turns the
 * feature on and a screen can do it, so a house that never did sees nothing
 * here.
 *
 * Off: one button per screen that can share its sound ("Play Kitchen screen's
 * sound"), which plays it in the rooms the session already has, in place of
 * the music. On: "Playing Kitchen screen's sound", one tap to stop, and the
 * honest line about the picture: the rooms are in step with each other and a
 * second or two behind it.
 */

import { el } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { t } from '../../core/i18n.js';
import { textButton } from './parts.js';
// Its words are music.json's, which comes with the screen (view.js `styles`).
import '../music/words.js';

/** "Kitchen screen's sound": the source's name, from the screen's. */
export function sourceName(name) {
  const text = String(name ?? '').trim();
  return t(/screen|شاشة/i.test(text) ? 'music.screenSound.nameAsIs' : 'music.screenSound.name', { name: isolate(text) });
}

export function createScreenSound({ controller }) {
  const state = el('b', { class: 'hd-mm__soundstate' });
  const acts = el('div', { class: 'hd-mm__soundacts' });
  const note = el('p', { class: 'hd-mm__soundnote', attrs: { role: 'status' } });
  const root = el('section', {
    class: 'hd-mm__sound',
    attrs: { 'aria-label': t('music.screenSound.title') },
    children: [el('div', { class: 'hd-mm__soundrow', children: [state, acts] }), note],
  });
  root.hidden = true;
  let drawn = '';

  function paint(session) {
    const sound = session.active ? session.screen_sound : null;
    root.hidden = !sound;
    const key = sound ? JSON.stringify(sound) : '';
    if (key === drawn) return;
    drawn = key;
    if (!sound) return;
    const buttons = [];
    const lines = [];
    let words = '';
    if (sound.on) {
      words = t('music.screenSound.playing', { source: sourceName(sound.on.name) });
      buttons.push(textButton(t('music.screenSound.stop'), () => controller.stopScreenSound(), 'hd-mm__soundstop'));
      lines.push(t('music.screenSound.behind'));
      if (sound.on.silenced) lines.push(t('music.screenSound.silenced'));
    } else {
      for (const source of sound.sources ?? []) {
        buttons.push(textButton(
          t('music.screenSound.play', { source: sourceName(source.name) }),
          () => controller.playScreenSound(source),
          'hd-mm__soundstart',
        ));
      }
      if (buttons.length) lines.push(t('music.screenSound.replaces'));
    }
    root.dataset.on = String(Boolean(sound.on));
    state.textContent = words;
    state.hidden = !words;
    acts.replaceChildren(...buttons);
    note.replaceChildren(...lines.map((line) => el('span', { text: line })));
    note.hidden = !lines.length;
  }

  return { root, paint };
}
