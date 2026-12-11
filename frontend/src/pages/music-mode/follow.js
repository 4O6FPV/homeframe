/**
 * Music mode — "Follow me" (docs/help/music-follow.md): the session following
 * one person from room to room. Painted from the session's `follow` block,
 * which is absent (null) until the household turns the feature on, so a house
 * that never did sees nothing here.
 *
 * Off: one button per person the house can place ("Follow Alex"), or a plain
 * line saying nobody can be followed yet. On: "Following Alex" with a one-tap
 * stop, why the music stayed where it is when it could not come along, a
 * Resume after it paused for someone who left, and the session's last moves.
 */

import { el } from '../../core/dom.js';
import { t } from '../../core/i18n.js';
import { textButton } from './parts.js';

/** Why the music did not follow into a room: the codes the server sends. */
const KEPT = new Set(['no_speaker', 'asleep', 'busy', 'not_allowed', 'night', 'excluded']);
/** The most moves listed. */
const MOVES_SHOWN = 3;

/** The sentences under "Following <name>": what following is doing, or why not. */
export function followSentences(follow) {
  if (!follow?.on) return [];
  const name = follow.person?.name ?? '';
  const note = follow.note ?? {};
  const out = [];
  if (follow.paused) {
    out.push(t(note.code === 'paused_lost' ? 'music.follow.paused.lost' : 'music.follow.paused.away', { name }));
    if (follow.back) out.push(t('music.follow.back', { name }));
  } else if (note.code === 'away' || note.code === 'lost') {
    out.push(t(`music.follow.waiting.${note.code}`, { name }));
  } else if (note.code === 'left') {
    out.push(t('music.follow.left', { name, room: note.room ?? '' }));
  } else if (KEPT.has(note.code)) {
    out.push(t(`music.follow.kept.${note.code}`, { name, room: note.room ?? '' }));
    if (note.kept) out.push(t('music.follow.stillIn', { room: note.kept }));
  }
  return out;
}

/** One move, in words. */
export function moveWords(move) {
  return move.from
    ? t('music.follow.move', { who: move.who, from: move.from, to: move.to })
    : t('music.follow.moveFirst', { who: move.who, to: move.to });
}

export function createFollow({ controller }) {
  const state = el('b', { class: 'hd-mm__followstate' });
  const acts = el('div', { class: 'hd-mm__followacts' });
  const note = el('p', { class: 'hd-mm__follownote', attrs: { role: 'status' } });
  const log = el('ul', { class: 'hd-mm__followlog', attrs: { 'aria-label': t('music.follow.log') } });
  const root = el('section', {
    class: 'hd-mm__follow',
    attrs: { 'aria-label': t('music.follow.title') },
    children: [el('div', { class: 'hd-mm__followrow', children: [state, acts] }), note, log],
  });
  root.hidden = true;
  let drawn = '';

  function paint(session) {
    const follow = session.active ? session.follow : null;
    root.hidden = !follow;
    const key = follow ? JSON.stringify(follow) : '';
    if (key === drawn) return;
    drawn = key;
    if (!follow) return;
    root.dataset.status = follow.status ?? 'off';
    const buttons = [];
    let words = '';
    let lines = [];
    if (follow.on) {
      words = t('music.follow.on', { name: follow.person?.name ?? '' });
      if (follow.paused) buttons.push(textButton(t('music.follow.resume'), () => controller.resumeFollow(), 'is-primary hd-mm__followresume'));
      buttons.push(textButton(t('music.follow.stop'), () => controller.setFollow(false), 'hd-mm__followstop'));
      lines = followSentences(follow);
    } else {
      const able = (follow.people ?? []).filter((person) => person.signal);
      for (const person of able) {
        buttons.push(textButton(t('music.follow.start', { name: person.name }), () => controller.setFollow(true, person), 'hd-mm__followstart'));
      }
      // Said plainly: nobody the house can place, so nobody to follow.
      if (!able.length) lines = [t('music.follow.none')];
    }
    state.textContent = words;
    state.hidden = !words;
    acts.replaceChildren(...buttons);
    note.replaceChildren(...lines.map((line) => el('span', { text: line })));
    note.hidden = !lines.length;
    const moves = follow.on ? (follow.moves ?? []).slice(-MOVES_SHOWN).reverse() : [];
    log.replaceChildren(...moves.map((move) => el('li', { text: moveWords(move) })));
    log.hidden = !moves.length;
  }

  return { root, paint };
}
