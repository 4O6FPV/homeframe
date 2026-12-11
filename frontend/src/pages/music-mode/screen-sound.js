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
 *
 * With no session (the start view, `createScreenSoundStart`): the same
 * button per screen, under the rooms picked there. It starts a session whose
 * source is that screen's sound, whether or not the screen is playing
 * anything yet: the rooms then carry whatever it plays next.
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

/**
 * The start view's way in: nothing is playing, the rooms are picked on that
 * view (`rooms()` gives their ids), and one press per screen starts it.
 * Hidden wherever the session's `screen_sound` is absent (the feature is off
 * or no screen can), so a house that never turned it on sees nothing.
 */
export function createScreenSoundStart({ controller, rooms }) {
  const acts = el('div', { class: 'hd-mm__soundacts' });
  const note = el('p', { class: 'hd-mm__soundnote', attrs: { role: 'status' } });
  const root = el('section', {
    class: ['hd-mm__sound', 'hd-mm__sound--start'],
    attrs: { 'aria-label': t('music.screenSound.title') },
    children: [el('b', { class: 'hd-mm__soundstate', text: t('music.screenSound.title') }), acts, note],
  });
  root.hidden = true;
  let drawn = '';
  let starting = false;
  let last = null;

  async function start(source) {
    const picked = rooms();
    if (starting || !picked.length) return;
    starting = true;
    paint(last);
    try {
      await controller.playScreenSound(source, picked);
    } finally {
      starting = false;
      paint(last);
    }
  }

  function paint(session) {
    last = session;
    const sources = !session || session.active ? [] : session.screen_sound?.sources ?? [];
    // No rooms to pick from: nowhere to play it.
    const offered = sources.length > 0 && (session.rooms?.length ?? 0) > 0;
    root.hidden = !offered;
    if (!offered) { drawn = ''; return; }
    const ready = rooms().length > 0 && !starting;
    const key = JSON.stringify([sources, ready, starting]);
    if (key === drawn) return;
    drawn = key;
    const focused = sources.findIndex((_, at) => acts.children[at] === globalThis.document?.activeElement);
    acts.replaceChildren(...sources.map((source) => {
      const button = textButton(
        t('music.screenSound.play', { source: sourceName(source.name) }),
        () => start(source),
        'hd-mm__soundstart',
      );
      // Not `disabled`: a button that loses the focus when pressed drops a
      // keyboard's place on the screen. It says why it does nothing instead.
      button.setAttribute('aria-disabled', String(!ready));
      return button;
    }));
    if (focused >= 0) acts.children[focused]?.focus({ preventScroll: true });
    const line = starting ? t('music.screenSound.starting')
      : rooms().length ? t('music.screenSound.idle') : t('music.screenSound.pickFirst');
    note.replaceChildren(el('span', { text: line }), ...(starting ? [] : [el('span', { text: t('music.screenSound.behind') })]));
  }

  return { root, paint };
}
