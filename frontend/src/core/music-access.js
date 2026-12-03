/**
 * How much of the music this screen may use (docs/PERMISSIONS.md, "Guest
 * music", #67): `full`, `queue` (see what plays and add songs to the queue,
 * nothing else) or `none`. The server says so in hello (`access.music`,
 * `access.play_next`) and refuses the rest whatever is drawn; this is so the
 * glass does not offer what it may not do.
 */

import { t } from './i18n.js';

let access = { level: 'full', playNext: true };
const listeners = new Set();

const LEVELS = new Set(['full', 'queue', 'none']);

/** From hello's `access` (absent: an unrestricted screen, full). */
export function setMusicAccess(said) {
  const level = LEVELS.has(said?.music) ? said.music : 'full';
  const playNext = level === 'full' || said?.play_next === true;
  if (level === access.level && playNext === access.playNext) return;
  access = { level, playNext };
  for (const fn of listeners) fn(access);
}

export function musicAccess() {
  return access;
}

/** A guest's screen: add to the queue, nothing else. */
export function queueOnly() {
  return access.level === 'queue';
}

export function onMusicAccess(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** 1st, 2nd, 3rd, 11th, 22nd. */
export function ordinal(n) {
  const tens = n % 100;
  if (tens >= 10 && tens <= 20) return `${n}th`;
  return `${n}${{ 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] ?? 'th'}`;
}

/** What a guest is told after adding a song: "Added · 3rd in line". */
export function addedWords(reply) {
  const position = Number(reply?.added?.position);
  return Number.isInteger(position) && position > 0
    ? t('music.guest.addedInLine', { place: ordinal(position) })
    : t('music.guest.added');
}
