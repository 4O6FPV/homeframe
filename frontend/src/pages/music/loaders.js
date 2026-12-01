/**
 * Music — what the face asks the server for when it mounts: the players and
 * the library's shelves, and the backing-off retry while Music Assistant is
 * not answering. Installed onto the face by `createMusicFace`.
 */

import { scopeOf } from '../../core/playing.js';
import { groupingNote, initialSelection, partitionPlayers } from './model.js';

/** Rows a library shelf asks for on the low tier (24, the server's default, elsewhere). */
export const LOW_TIER_SHELF = 8;

export function installLoaders(f) {
  const { ctx, preferName, state, say, allPlayers, selectedNames, missing } = f;

  /* When the server is not answering, say so — and keep asking.
   *
   * With Music Assistant down the tab read "NO SPEAKERS AVAILABLE" over a
   * blank card and never said why, and stayed that way until somebody left
   * the tab and came back. Two codes mean "no server": `not_connected` (the
   * container is down, the address is wrong) and `timeout`; a rejected token
   * is a settings mistake and is said once. A 503 `not_configured` is a house
   * without Music Assistant and stays quiet by design — that face already
   * says everything an unconfigured house needs.
   *
   * The retry backs off 5 s, 15 s, then every 30 s while the tab is open and
   * the room list is still empty, and stops the moment players arrive or the
   * face is torn down. */
  const RETRY_MS = [5000, 15000, 30000];
  const NOT_ANSWERING = new Set(['not_connected', 'timeout', 'invalid_token', 'auth_required']);
  const RETRIED = new Set(['not_connected', 'timeout']);
  let retryTimer = null;
  let retries = 0;
  const reasonFor = (error) =>
    NOT_ANSWERING.has(error?.code)
      ? (error?.message || 'Could not reach Music Assistant')
      : null;
  const scheduleRetry = (error) => {
    clearTimeout(retryTimer);
    retryTimer = null;
    if (state.players.length || !RETRIED.has(error?.code)) return;
    const delay = RETRY_MS[Math.min(retries, RETRY_MS.length - 1)];
    retries += 1;
    retryTimer = setTimeout(() => {
      retryTimer = null;
      loadPlayers();
      // The shelves failed for the same reason the players did; the
      // placeholders they left behind are waiting on this very retry.
      loadShelves();
    }, delay);
  };

  const loadPlayers = () =>
    Promise.resolve(
      // Optional for the same reason as loadShelves below: this face also
      // renders in the admin's builder canvas, where the context carries no
      // `api` at all — dereferencing it threw synchronously, before the
      // .catch could absorb anything, and every board with a music widget
      // said "Music failed to render".
      typeof ctx.api?.musicPlayers === 'function' ? ctx.api.musicPlayers() : null,
    )
      .then((body) => {
        state.reason = null;
        retries = 0;
        state.players = body?.players ?? [];
        const split = partitionPlayers(state.players, scopeOf(ctx.dashboard), ctx.states);
        state.scoped = split.scoped;
        state.rest = split.rest;
        state.missing = split.missing;
        state.explicit = split.explicit;
        state.entityFor = split.entityFor ?? new Map();
        // Named on the glass, with the entity id, because that is the string
        // whoever authored the board has to go and fix.
        missing.hidden = state.missing.length === 0;
        missing.textContent = state.missing.length
          ? `This board names ${state.missing.join(', ')}, which Music Assistant does not have`
          : '';
        const first = f.wantedId() ?? initialSelection(state, preferName);
        if (first) state.selected.add(first);
        f.paintRooms();
        if (allPlayers().length) {
          say(first ? groupingNote(selectedNames(), allPlayers().length) : 'Pick a room');
        }
      })
      .catch((error) => {
        // Honest where it matters: the chip row itself says no speakers came,
        // and the note and the card say why when the server said.
        state.players = [];
        state.scoped = [];
        state.rest = [];
        state.reason = reasonFor(error);
        f.paintRooms();
        if (state.reason) say(state.reason, 'error');
        scheduleRetry(error);
      });

  /**
   * The shelves, once, when the tab mounts.
   *
   * The music tab used to open on an empty search box and a line saying to
   * search — a surface that asks a question instead of offering an answer.
   * "I'd prefer to even just have suggestions loaded have it ready to play etc
   * just like music assistant."
   *
   * Three failure modes are all handled the same honest way: Music Assistant
   * unreachable, a server with an empty library, or somebody who typed while
   * this was still in flight. In every case the search prompt stays and nothing
   * is claimed — what must not happen is a shelf heading over nothing, or a
   * slow library arriving on top of results somebody has already searched for.
   */
  /* Fewer rows on the low tier: each is a button, its cover, two lines and
   * two marks, and the desk Pi 3 restyles Find music whole whenever it comes
   * back to the glass (~0.15 ms an element). 24 a shelf were 61 rows, ~370 of
   * its ~520 elements, nearly all below the fold (desk, 2026-11-28); search
   * reaches the rest. */
  const shelfLimit = () => (globalThis.document?.documentElement?.dataset?.tier === 'low' ? { limit: LOW_TIER_SHELF } : undefined);
  const loadShelves = () =>
    Promise.resolve(
      // Optional on purpose: this face also renders in the admin's builder
      // preview, where `api` is a stub with only the calls the canvas needs.
      // A missing library reader there means no shelves, not a broken card.
      typeof ctx.api?.musicLibrary === 'function' ? ctx.api.musicLibrary(shelfLimit()) : null,
    )
      .then((body) => {
        const shelves = body?.shelves ?? {};
        if (state.query) return;
        /* The same library as on screen is not painted again. A kept page reads
         * its shelves once more each time it is opened (window-open.js refresh),
         * and rebuilding the same rows re-inserted every cover: the art popped
         * in again ~550 ms after the page had landed (uiqa crawl, kitchen,
         * 2026-11-27). */
        const seen = JSON.stringify(shelves);
        if (seen === state.shelvesShown) return;
        state.shelvesShown = seen;
        const groups = {};
        if (shelves.recent?.length) groups.tracks = shelves.recent;
        if (shelves.playlists?.length) groups.playlists = shelves.playlists;
        if (shelves.albums?.length) groups.albums = shelves.albums;
        // The shortcuts come off the same fetch rather than a second one, and
        // they are painted even when a search is already on screen: the left
        // card is not the results, and it should not go blank because somebody
        // typed.
        f.paintFavourites(shelves.playlists ?? shelves.recent ?? shelves.albums ?? []);
        if (!Object.keys(groups).length) return;
        f.paint(groups, { shelf: true });
      })
      .catch((error) => {
        // The search box still works, and the prompt already says so. A shelf
        // that could not load says nothing rather than apologizing — but it
        // must not keep the placeholders either. They stand in for "not yet",
        // and "not yet" is only true while a retry is coming (a server that is
        // down or timing out, `scheduleRetry`). A house with no Music
        // Assistant, or one that refuses the token, has answered: the shelf
        // hides itself the way an empty library does. Five placeholders that
        // never resolved were measured lying 123px past the foot of a short
        // card in the widget gallery, and wrapping into a clipped second row
        // on the desk's Media tab.
        if (!RETRIED.has(error?.code)) f.paintFavourites([]);
      });

  Object.assign(f, {
    loadPlayers,
    loadShelves,
    stopRetry: () => {
      clearTimeout(retryTimer);
      retryTimer = null;
    },
  });
}
