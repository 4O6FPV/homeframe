/**
 * The speaker sheet's group control: the words and the reasons a room cannot
 * join. Loaded after the sheet's first paint, so none of it is on the board's
 * start-up path (window-media.js).
 */

import { loadCatalogs, registerCatalog, registerCatalogLoaders, t } from '../core/i18n.js';
import { isolate } from '../core/format.js';
import { playerPhase } from '../core/playing.js';
import words from '../i18n/en/speaker.json';

registerCatalog('en', words);
registerCatalogLoaders(import.meta.glob(['../i18n/*/speaker.json', '!../i18n/en/**'], { import: 'default' }));

/** The words of the language this screen speaks, fetched once (English is here already). */
export function speakerWords() {
  return loadCatalogs().catch(() => {});
}

/** Why the music playing in `room` cannot move: its app does not share. */
export function hintText(room, attributes) {
  const app = attributes?.app_name;
  const key = attributes?.app_id === 'tv' ? 'tv' : app ? 'app' : 'other';
  return t(`rooms.hint.${key}`, { room: isolate(room), app: isolate(app) });
}

/** The group as one line: "Playing together in 3 rooms". */
export const groupText = (count) => t('rooms.group', { count });

/**
 * Why a room cannot be in the group, when there is music it could be in: said
 * on its row, not left as a missing button. Null when it has nothing to join
 * or can join.
 */
export function cannotJoin(id, states, { here, source, shareable }) {
  if (id === here || id === source) return null;
  const st = states?.[id];
  const phase = playerPhase(st);
  if ((phase === 'playing' || phase === 'paused') && !shareable(st)) {
    const a = st?.attributes ?? {};
    return String(a.app_id).toLowerCase() === 'tv' ? t('rooms.cant.tv')
      : t('rooms.cant.app', { app: isolate(a.app_name || a.app_id) });
  }
  if (!source) return null;
  if (phase === 'unavailable') return t('rooms.cant.gone');
  return shareable(states?.[source]) ? null : t('rooms.cant.source');
}

/**
 * A room's button, in or out of the group for a screen reader as the look says
 * it; a room that cannot join keeps its button, held, with the reason on its row.
 */
export function paintAction(row, action, why, room) {
  const node = row.action;
  const wasCant = node.hasAttribute('data-cant');
  node.classList.toggle('is-cant', Boolean(why));
  node.toggleAttribute('data-cant', Boolean(why));
  node.textContent = action ? action.label : t('rooms.cant.label');
  if (why) row.status.textContent = why;
  const name = action ? t(action.joined ? 'rooms.leave' : 'rooms.join', { room: isolate(room) }) : null;
  for (const [attr, value] of [
    ['aria-pressed', action ? String(Boolean(action.joined)) : null],
    ['aria-label', name],
    ['title', why],
    ['aria-disabled', why ? 'true' : wasCant ? null : undefined],
  ]) {
    if (value === undefined) continue;
    if (value === null) node.removeAttribute(attr);
    else node.setAttribute(attr, value);
  }
}
