/**
 * Music mode — lyrics, when the session carries them. The contract names
 * lyrics as a stretch goal (LRCLIB through Music Assistant) without a field,
 * so this reads `now_playing.lyrics`: plain text, or LRC (`[mm:ss.xx] line`),
 * whose current line is marked as the track plays. Absent, the tab is hidden.
 */

import { NAME, el } from '../../core/dom.js';
import { scrollBehavior } from '../../core/motion.js';

const LRC_LINE = /^\s*\[(\d+):(\d+(?:\.\d+)?)\](.*)$/;

/** `[{time, text}]` for LRC, or null for plain text. */
export function parseLyrics(text) {
  const lines = String(text ?? '').split(/\r?\n/);
  const timed = [];
  for (const line of lines) {
    const match = LRC_LINE.exec(line);
    if (match) timed.push({ time: Number(match[1]) * 60 + Number(match[2]), text: match[3].trim() });
  }
  return timed.length && timed.length >= lines.filter((line) => line.trim()).length / 2 ? timed : null;
}

export function lyricsOf(session) {
  const lyrics = session?.now_playing?.lyrics;
  return typeof lyrics === 'string' && lyrics.trim() ? lyrics : '';
}

export function createLyrics() {
  const root = el('div', { class: 'hd-mm__lyrics', attrs: { 'aria-live': 'off' } });
  let source = null;
  let timed = null;
  let currentLine = -1;

  function paint(session) {
    const text = lyricsOf(session);
    if (text === source) return;
    source = text;
    timed = parseLyrics(text);
    currentLine = -1;
    const lines = timed ? timed.map((line) => line.text) : text.split(/\r?\n/);
    root.replaceChildren(...lines.map((line) => el('p', { text: line || ' ', attrs: { ...NAME } })));
  }

  /** Mark the line being sung, from the live position. */
  function tick(position) {
    if (!timed) return;
    let index = -1;
    for (let i = 0; i < timed.length; i += 1) if (timed[i].time <= position) index = i;
    if (index === currentLine) return;
    root.children[currentLine]?.classList.remove('is-now');
    currentLine = index;
    const node = root.children[index];
    if (node) {
      node.classList.add('is-now');
      if (root.offsetParent) node.scrollIntoView?.({ block: 'center', behavior: scrollBehavior() });
    }
  }

  return { root, paint, tick };
}
