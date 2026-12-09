/**
 * The Volume sheet (window-bedside.js and the house menu open it): how loud
 * each kind of sound is on this tablet, saved per screen on the server
 * (backend api/android.py, models/panel.py `TabletVolume`) and sent to the app
 * at once. Voice replies and announcements set the media stream between them
 * (the louder), and the app turns the quieter down on its own player; calls
 * set the call stream as one starts; alarms is the level an alarm here rings
 * at when it has none of its own. Sleep sounds keep their own level.
 *
 * Each slider opens at the level saved, asked afresh: opened at the level the
 * page read when it loaded, a sheet set to 100% came back at 53% (the bedside
 * tablet, 2026-11-03). Each is sent when the finger lifts.
 */

import { el, setText } from '../core/dom.js';
import { t } from '../core/i18n.js';
import { createSlider } from '../core/slider.js';
import { label, levelReadout, sheetNote } from './window-parts.js';

/** The sheet's levels: the setting, and its words in the catalog. */
export const KINDS = [
  { key: 'replies', words: 'volume.replies' },
  { key: 'announcements', words: 'volume.announcements' },
  { key: 'calls', words: 'volume.calls' },
  { key: 'alarms', words: 'volume.alarms' },
];
// The server answers with what it saved; for a while after a send, an answer
// asked before it may still be the old level, and the sent one is the truth.
const FRESH_MS = 20_000;
let lastSent = {};

/** For the tests. */
export function resetVolumeMemory() { lastSent = {}; }

/** One level of a Volume sheet: its name and readout over its slider. The
 * tablet's sheet and a wall screen's (window-sound.js) are built of these. */
export function levelCell(key, text, shown, slider) {
  slider.root.classList.add('hd-win__master', 'hd-volume__slider');
  return el('div', {
    class: 'hd-volume__kind',
    attrs: { 'data-kind': key },
    children: [el('div', { class: 'hd-volume__head', children: [label(text), shown] }), slider.root],
  });
}

/** A Volume sheet's levels, side by side where the glass is wide. */
export function levelCells(nodes) {
  return el('div', { class: 'hd-volume__kinds', children: nodes });
}

/**
 * `levels`: what the opener last heard ({replies, announcements, calls,
 * alarms}). `onChange(levels)`: each change, so the opener opens at it next time.
 */
export function volumeSheet(w, { levels = null, onChange = () => {} } = {}) {
  const live = w.live;
  const panelId = live.panelId ?? null;
  const now = { ...(levels || {}) };
  const touched = new Set();
  const rows = KINDS.map(({ key, words }) => {
    const text = t(words);
    const shown = levelReadout();
    const slider = createSlider({
      value: level(key),
      label: text,
      stream: false,
      onInput: (value) => { now[key] = Math.round(value); paint(key); },
      onCommit: (value) => send(key, value),
    });
    const node = levelCell(key, text, shown, slider);
    return { key, node, shown, slider };
  });
  const body = el('div', {
    class: 'hd-sleep hd-volume',
    children: [
      levelCells(rows.map((r) => r.node)),
      sheetNote(t('volume.sleepNote')),
    ],
  });

  function level(key) {
    const value = Number(now[key]);
    return Number.isFinite(value) ? value : 50;
  }

  async function send(key, value) {
    const next = Math.max(0, Math.min(100, Math.round(value)));
    now[key] = next;
    touched.add(key);
    lastSent[key] = { percent: next, at: Date.now() };
    paint(key);
    onChange({ ...now });
    try {
      await live.api.setVolume(panelId, { [key]: next });
    } catch (error) {
      w.showNote?.(error?.message || t('window.note.failed'), 'warning');
    }
  }

  function paint(key) {
    for (const row of rows) {
      if (key && row.key !== key) continue;
      // Not known yet (a tablet app too old to report its call volume): the row
      // waits rather than read 0%, which looked like muted (2026-11-04).
      const known = now[row.key] != null && Number.isFinite(Number(now[row.key]));
      row.node.hidden = !known;
      setText(row.shown, known ? `${level(row.key)}%` : '–');
    }
  }

  function show(key, value) {
    if (!Number.isFinite(value) || touched.has(key)) return;
    now[key] = value;
    rows.find((r) => r.key === key).slider.setValue(value);
  }

  return {
    title: t('sound.title'),
    icon: 'volumeHigh',
    sections: [body],
    paint: () => {},
    start() {
      // Just sent: that, not an answer that may predate it.
      for (const { key } of KINDS) {
        const sent = lastSent[key];
        if (sent && Date.now() - sent.at < FRESH_MS) show(key, sent.percent);
      }
      paint();
      // The levels saved now, not the ones this page read when it loaded.
      if (!panelId) return;
      live.api.volume?.(panelId).then((reply) => {
        const saved = reply?.levels || {};
        for (const { key } of KINDS) {
          const sent = lastSent[key];
          if (sent && Date.now() - sent.at < FRESH_MS) continue;
          show(key, Number(saved[key] ?? NaN));
        }
        paint();
        onChange({ ...now });
      }, () => {});
    },
    destroy: () => {},
  };
}

/** Whether a `GET …/android/volume` answer is a tablet's (a Pi's is a 409). */
export function hasVolume(reply) {
  return Boolean(reply && (Number.isFinite(reply.percent) || reply.levels));
}
