/**
 * A wall screen's own Volume sheet (the house menu and the bedside row open
 * it): how loud its speaker is, how much its microphone hears, and the voice
 * assistant's mute, on a Pi or a PC screen with a microphone and a speaker of
 * its own. The tablet's is window-volume.js; this one looks and works the
 * same (the same rows, sliders and readouts), over the wall's settings.
 *
 * The levels are the screen's own settings on the server, the ones its admin
 * page edits (backend api/screen_av.py `…/av/levels`, models/panel.py
 * `ScreenAv`): a level set here shows there, and the other way around. The
 * screen's agent sets it on the real device at once (agent av.py).
 *
 * Each row is there only where the screen has the thing: no microphone, no
 * microphone row; the mute only while the voice assistant is on. Each slider
 * is sent when the finger lifts, as the tablet's are.
 *
 * While the sheet is open it asks for the levels again every few seconds, so
 * a level changed in the admin moves the slider here without the sheet being
 * closed. This file loads on demand: none of it is in the start-up bundle.
 */

import { el, setText } from '../core/dom.js';
import { t } from '../core/i18n.js';
import { createSlider } from '../core/slider.js';
import { levelReadout, row, rowLevel, rowName, switchButton } from './window-parts.js';
import { levelCell, levelCells } from './window-volume.js';

/** Said on the window when a level set here is saved: `detail` is the server's answer. */
export const WALL_SOUND_EVENT = 'homeframe-wall-sound';

/** How often an open sheet asks for the levels again (the admin may have changed one). */
export const FOLLOW_MS = 3000;

/** The sheet's sliders: the answer's part, the setting it changes, its words. */
export const PARTS = [
  { key: 'speaker', setting: 'speaker_volume', words: 'sound.speaker' },
  { key: 'microphone', setting: 'microphone_volume', words: 'sound.microphone' },
];

/** Whether a `GET …/av/levels` answer is a wall with something to set. */
export function hasWallSound(reply) {
  return Boolean(reply && (reply.speaker || reply.microphone));
}

/**
 * `sound`: what the opener last heard (`{speaker, microphone, voice}`, each
 * `{volume}` / `{muted}` or null). `onChange(sound)`: each change, so the
 * opener opens at it next time.
 */
export function wallSoundSheet(w, { sound = null, onChange = () => {} } = {}) {
  const live = w.live;
  const panelId = live.panelId ?? null;
  let now = { speaker: null, microphone: null, voice: null, ...(sound || {}) };
  // How often a finger here changed each part, and how many of those changes
  // are still on their way: an answer asked before a change, or while one is
  // being saved, does not take it back.
  const edits = { speaker: 0, microphone: 0, voice: 0 };
  const saving = { speaker: 0, microphone: 0, voice: 0 };
  let follow = null;

  const sliders = PARTS.map(({ key, setting, words }) => {
    const text = t(words);
    const shown = levelReadout();
    const slider = createSlider({
      value: now[key]?.volume ?? 0,
      label: text,
      stream: false,
      onInput: (value) => { now = { ...now, [key]: { volume: Math.round(value) } }; paint(); },
      onCommit: (value) => send(key, { [setting]: clampLevel(value) }, { volume: clampLevel(value) }),
    });
    return { key, node: levelCell(key, text, shown, slider), shown, slider };
  });

  const mute = switchButton(t('sound.mute'), () => {
    const muted = !now.voice?.muted;
    send('voice', { voice_muted: muted }, { muted });
  });
  mute.setAttribute('role', 'switch');
  const muteHint = rowLevel();
  setText(muteHint, t('sound.mute.hint'));
  const muteRow = row([
    el('span', { class: 'hd-sound__mute-text', children: [rowName(t('sound.mute')), muteHint] }),
    mute,
  ], ['hd-sound__mute']);
  muteRow.dataset.kind = 'voice';

  const body = el('div', {
    class: 'hd-sleep hd-volume hd-sound',
    children: [levelCells(sliders.map((s) => s.node)), muteRow],
  });

  function clampLevel(value) {
    return Math.max(0, Math.min(100, Math.round(value)));
  }

  async function send(key, change, next) {
    const before = now[key];
    now = { ...now, [key]: next };
    edits[key] += 1;
    saving[key] += 1;
    paint();
    onChange({ ...now });
    try {
      const saved = await live.api.setWallSound(panelId, change);
      // The server's word for what it saved, for this part only: the others
      // may be mid-drag.
      if (saved?.[key]) now = { ...now, [key]: saved[key] };
      // What plays on this screen follows its speaker (pages/wall-watch/player.js).
      if (saved) globalThis.dispatchEvent?.(new CustomEvent(WALL_SOUND_EVENT, { detail: saved }));
    } catch (error) {
      // Not saved: the sheet says so, and shows what still holds.
      now = { ...now, [key]: before };
      const part = sliders.find((s) => s.key === key);
      if (part && before?.volume != null) part.slider.setValue(before.volume);
      w.showNote?.(error?.message || t('window.note.failed'), 'warning');
    }
    saving[key] -= 1;
    paint();
    onChange({ ...now });
  }

  function paint() {
    for (const part of sliders) {
      const have = now[part.key];
      part.node.hidden = !have;
      // Not known yet (nothing saved, and the device has not said): a dash,
      // never a made-up number.
      setText(part.shown, have?.volume == null ? '–' : `${have.volume}%`);
    }
    muteRow.hidden = !now.voice;
    const muted = Boolean(now.voice?.muted);
    mute.setAttribute('aria-checked', String(muted));
    mute.classList.toggle('is-on', muted);
  }

  /** Ask for the levels as they are now; each part is taken unless a finger
   * changed it since the question, is on it, or its change is being saved. */
  function ask() {
    const asked = { ...edits };
    return live.api.wallSound(panelId).then((reply) => {
      if (!reply) return;
      for (const key of ['speaker', 'microphone', 'voice']) {
        const part = sliders.find((s) => s.key === key);
        if (edits[key] !== asked[key] || saving[key] > 0 || part?.slider.isDragging()) continue;
        now = { ...now, [key]: reply[key] ?? null };
        if (part && now[key]?.volume != null) part.slider.setValue(now[key].volume);
      }
      paint();
      onChange({ ...now });
    }, () => {});
  }

  return {
    title: t('sound.title'),
    icon: 'volumeHigh',
    sections: [body],
    paint: () => {},
    start() {
      paint();
      // The levels saved now (the admin may have changed them), not the ones
      // this page read when it loaded.
      if (!panelId || !live.api.wallSound) return;
      ask();
      // And while it is open: a level changed in the admin moves the slider here.
      follow = setInterval(ask, FOLLOW_MS);
    },
    destroy: () => { clearInterval(follow); follow = null; },
  };
}
