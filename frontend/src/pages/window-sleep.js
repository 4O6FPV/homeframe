/**
 * The Sleep sounds sheet (window-bedside.js opens it): rain, a fan, the sea,
 * played by this screen through the night (backend alarms/sleep_sounds.py;
 * the tablet app plays it, so a page reload does not cut it off).
 *
 * Pick a sound, how loud, and for how long ("All night" runs until the next
 * alarm here, and fades out ahead of it), then Play. While one plays the sheet
 * says which and until when, and Stop fades it out.
 */

import { el, setText } from '../core/dom.js';
import { formatTime, isolate } from '../core/format.js';
import { createSlider } from '../core/slider.js';
import { getSleepSound, onSleepSound, setSleepSound } from '../core/sleep-sound.js';
import { chip, chips, label, levelReadout, sheetNote } from './window-parts.js';

export const TIMERS = [
  { minutes: 15, text: '15 min' },
  { minutes: 30, text: '30 min' },
  { minutes: 60, text: '1 hour' },
  { minutes: 120, text: '2 hours' },
  { minutes: null, text: 'All night' },
];
const VOLUME_STEP = 10;

/** "Rain until 11:40 PM", "Fan all night": what the button and the sheet say. Pure. */
export function playingLine(state, names = {}) {
  if (!state?.playing) return '';
  const name = isolate(names[state.sound] ?? state.sound);
  return state.until ? `${name} until ${formatTime(new Date(state.until))}` : `${name} all night`;
}

export function sleepSheet(w) {
  const live = w.live;
  const panelId = live.panelId ?? null;
  const body = el('div', { class: 'hd-sleep' });
  const status = sheetNote();
  let sounds = [];
  const choice = { sound: null, volume: 40, minutes: 60 };

  const said = (error) => w.showNote?.(error?.message || 'That did not go through', 'warning');
  const names = () => Object.fromEntries(sounds.map((s) => [s.id, s.name]));

  // How loud: a slider (built once, so a repaint never drops a drag) and the
  // steps. While a sound plays it changes that sound at once; otherwise it is
  // the level Play starts at.
  const level = levelReadout();
  const slider = createSlider({
    value: choice.volume, min: VOLUME_STEP, max: 100, label: 'Sleep sound volume',
    onInput: (value) => { choice.volume = Math.round(value); setText(level, `${choice.volume}%`); },
    onCommit: (value) => setLevel(value, { fromSlider: true }),
    // Sent on release only: each answer repaints the sheet, which would drop the drag.
    stream: false,
  });
  slider.root.classList.add('hd-win__master');
  function setLevel(next, { fromSlider = false } = {}) {
    choice.volume = Math.max(VOLUME_STEP, Math.min(100, Math.round(next)));
    if (getSleepSound().playing && panelId && live.api.sleepVolume) {
      send(() => live.api.sleepVolume(panelId, choice.volume));
    }
    if (fromSlider) setText(level, `${choice.volume}%`);
    else paint();
  }

  async function send(request) {
    try {
      setSleepSound(await request());
    } catch (error) {
      said(error);
    }
  }

  function paint() {
    const now = getSleepSound();
    if (now.playing) {
      choice.sound = choice.sound ?? now.sound;
      choice.volume = now.volume ?? choice.volume;
    }
    choice.sound = choice.sound ?? sounds[0]?.id ?? null;
    setText(status, now.playing ? `Playing: ${playingLine(now, names())}` : 'Nothing playing');

    const soundChips = chips(sounds.map((s) => {
      const c = chip(s.name, () => { choice.sound = s.id; paint(); });
      c.classList.toggle('is-solid', s.id === choice.sound);
      return c;
    }), 'hd-sleep__sounds');
    setText(level, `${choice.volume}%`);
    slider.setValue(choice.volume);
    const volume = chips([
      chip('−', () => setLevel(choice.volume - VOLUME_STEP), { label: 'Quieter' }),
      level,
      chip('+', () => setLevel(choice.volume + VOLUME_STEP), { label: 'Louder' }),
    ], 'hd-sleep__volume');
    const timers = chips(TIMERS.map((t) => {
      const c = chip(t.text, () => { choice.minutes = t.minutes; paint(); });
      c.classList.toggle('is-solid', t.minutes === choice.minutes);
      return c;
    }));
    const play = chip(now.playing ? 'Play this instead' : 'Play', () => {
      if (!choice.sound || !panelId) return;
      send(() => live.api.sleepPlay(panelId, { sound: choice.sound, volume: choice.volume, minutes: choice.minutes }));
    }, { solid: true });
    const stopChip = now.playing ? chip('Stop', () => panelId && send(() => live.api.sleepStop(panelId))) : null;

    // Two columns where the sheet is wide (alarms.css): the sounds, and beside
    // them how loud and how long. Play and Stop stand beside what is playing,
    // at the top: at the foot of the second column the bedside's 601 px glass
    // cut Play in half under the sheet's fade (2026-11-27).
    body.replaceChildren(
      el('div', { class: 'hd-sleep__head', children: [status, chips([play, stopChip], 'hd-sleep__end')] }),
      el('div', { class: 'hd-sleep__cols', children: [
        el('div', { class: 'hd-sleep__col', children: [label('Sound'), soundChips] }),
        el('div', { class: 'hd-sleep__col', children: [
          label('Volume'), slider.root, volume,
          label('For'), timers,
        ] }),
      ] }),
    );
  }

  const unlisten = onSleepSound(paint);
  return {
    title: 'Sleep sounds',
    icon: 'sleep',
    // The full width: eleven sounds beside the controls, nothing to scroll.
    wide: true,
    sections: [body],
    paint: () => {},
    start: () => {
      paint();
      live.api.sounds?.().then((reply) => {
        sounds = (reply?.sounds ?? []).filter((s) => s.kind === 'sleep');
        paint();
      }, said);
      if (panelId) live.api.sleepSound?.(panelId).then(setSleepSound, () => {});
    },
    destroy: () => unlisten(),
  };
}
