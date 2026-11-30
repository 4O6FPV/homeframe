/**
 * The music face, opened as a detail screen.
 *
 * There is exactly one music surface in this house and it lives in
 * `pages/music.js`. This file is the *second mount* of it: the Search action on
 * a speaker's own player screen, which knows which speaker it is about and can
 * therefore start with that room pressed.
 *
 * It used to be the only mount, and building the search box, the room chips,
 * the grouping note and the result rows a second time for the board would have
 * been two implementations of the same screen — two things to fix and one to
 * forget. So the face moved out and this became eleven lines of framing.
 *
 * The pure helpers are re-exported because they are genuinely about music
 * results rather than about a screen, and several call sites and tests already
 * reach for them here.
 */

import { createMusicFace } from '../pages/music.js';
import { openDetail } from './screen.js';

export {
  SEARCH_DEBOUNCE_MS,
  KIND_LABELS,
  subtitleFor,
  orderPlayers,
  initialSelection,
  groupingNote,
} from '../pages/music.js';

/**
 * @param {object} ctx the widget context — needs `api` and `notify`
 * @param {object} [options]
 * @param {HTMLElement} [options.origin] the card this opened from
 * @param {string} [options.preferName] room to preselect, by player name —
 *   the screen this opened from knows which speaker it is about
 */
export function openMusicSearch(ctx, { origin = null, preferName = '' } = {}) {
  const face = createMusicFace(ctx, { preferName });

  const screen = openDetail({
    title: 'Music',
    subtitle: 'Search and play',
    body: face.root,
    origin,
    update: (states, changed) => face.update(states, changed),
    onClose: () => face.destroy(),
  });
  screen.root.dataset.domain = 'media_player';

  return { ...screen, _face: face, _state: face._state, _search: face._search, _field: face._field };
}
