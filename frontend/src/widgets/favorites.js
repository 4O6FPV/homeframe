/**
 * The idle face of a media card: favorite chips that *start* music.
 *
 * Every transport control on the panel steers playback that already exists;
 * until now nothing on any board could begin it. This is the missing half of
 * the media fabric (v2 refinement #2): a handful of authored favorites —
 * name + Music Assistant URI — rendered as touch-floor chips on a card whose
 * player is idle. One tap from rest starts music in that card's room. When
 * the player is active the normal now-playing face wins and the chips leave.
 *
 * Shared by the media tile and the media-center card so the mechanism is one
 * thing, authored once, behaving identically everywhere it appears.
 *
 * **The chip plays through Music Assistant, not Home Assistant.** A favorite
 * is an MA URI (`spotify://playlist/…`, `library://album/…`) and the play
 * endpoint wants an MA player id, while the tile is bound to an HA entity.
 * The bridge is the player *name*: MA and HA both call the kitchen speaker
 * "Kitchen". Matching is exact (case-insensitive, punctuation-blind) and
 * never fuzzy — a guess that starts music in the wrong room is worse than an
 * error that names the mismatch — with a `music_player` config override for
 * the house whose names genuinely differ.
 *
 * **The chips only appear when they would work.** Rendering is gated on
 * `musicStatus.available`, so a house without Music Assistant never grows
 * buttons that report a fault when pressed — the same rule the media detail
 * screen follows for its Search button.
 */

import { NAME, el, icon as iconEl } from '../core/dom.js';
import { friendlyName, isolate } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { matchMusicPlayer } from '../core/playing.js';

/**
 * The authored favorites, whatever shape the board wrote them in.
 *
 * The canonical form is `[{name, uri}]`; the admin's text field writes
 * "Morning jazz=library://playlist/5, News=radio://…" (split on the *first*
 * `=`, since URIs may contain their own). Anything else — a null, a half
 * entry, a bare string — is dropped rather than rendered as a chip that
 * plays nothing.
 */
export function parseFavorites(raw) {
  const entries = Array.isArray(raw)
    ? raw.map((entry) =>
        entry && typeof entry === 'object' ? { name: entry.name, uri: entry.uri } : null)
    : typeof raw === 'string'
      ? raw.split(',').map((token) => {
          const split = token.indexOf('=');
          if (split < 0) return null;
          return { name: token.slice(0, split).trim(), uri: token.slice(split + 1).trim() };
        })
      : [];
  return entries.filter(
    (entry) => typeof entry?.name === 'string' && entry.name
      && typeof entry?.uri === 'string' && entry.uri,
  );
}

/**
 * @param {object} options
 * @param {() => object} options.live current widget context at event time
 * @param {() => string | null | undefined} options.targetEntity the HA entity
 *   the chips play at — resolved per tap, since a set tile's active member moves
 * @param {string} [options.className]
 * @param {(shown: boolean) => void} [options.onShown] told whenever visibility
 *   is recomputed — including the *async* recompute after musicStatus answers,
 *   which a caller wrapping the row in labelled chrome cannot see otherwise
 * @returns {{ root: HTMLElement, refresh: (idleFace?: boolean) => boolean }}
 *   `refresh(idleFace)` is called from the widget's update with whether the
 *   card is currently showing its idle face; returns whether the row shows.
 */
export function createFavoritesRow({ live, targetEntity, className = 'hd-media__favs',
                                     onShown = null }) {
  const root = el('div', {
    class: className,
    attrs: { role: 'group', 'aria-label': 'Play favorites' },
  });
  root.hidden = true;

  // null = never asked, 'pending' = asked, true/false = answered. Asked once
  // per mount, and only once a favorite exists to gate.
  let musicOk = null;
  let lastIdle = true;
  // Cached for the mount; cleared on failure so the next tap retries rather
  // than serving a dead promise forever.
  let playersPromise = null;

  const resolveTarget = async (ctx) => {
    const pinned = ctx.config?.music_player;
    if (typeof pinned === 'string' && pinned) return { id: pinned, name: pinned };
    const entityId = targetEntity();
    if (!entityId) return { error: 'No player is configured for this card' };
    const name = friendlyName(ctx.states?.[entityId] ?? null, {}, entityId);
    playersPromise ??= ctx.api.musicPlayers();
    let body;
    try {
      body = await playersPromise;
    } catch (error) {
      playersPromise = null;
      throw error;
    }
    const player = matchMusicPlayer(body?.players, name);
    if (!player) return { error: `No Music Assistant speaker called “${name}”` };
    if (player.available === false) return { error: `${player.name} isn't available right now` };
    return player;
  };

  const playFavorite = async (favorite) => {
    const ctx = live();
    try {
      const player = await resolveTarget(ctx);
      if (player.error) {
        ctx.notify?.(player.error, 'error');
        return;
      }
      await ctx.api.musicPlay(favorite.uri, player.id);
      ctx.notify?.(`Playing ${isolate(favorite.name)}`, 'info');
    } catch (error) {
      ctx.notify?.(error?.message ?? 'Could not play that', 'error');
    }
  };

  const paint = (favorites) => {
    const signature = favorites.map((entry) => `${entry.name}=${entry.uri}`).join(',');
    if (root.dataset.signature === signature) return;
    root.dataset.signature = signature;
    root.replaceChildren(
      ...favorites.map((favorite) =>
        el('button', {
          class: ['hd-btn', 'hd-fav'],
          attrs: { type: 'button', 'data-uri': favorite.uri },
          children: [iconEl(ICONS.music, { size: 16 }), el('span', { text: favorite.name, attrs: { ...NAME } })],
          on: {
            click: (event) => {
              // The tile itself has a tap action; a chip must not also fire it.
              event.stopPropagation();
              playFavorite(favorite);
            },
            pointerdown: (event) => event.stopPropagation(),
          },
        }),
      ),
    );
  };

  function refresh(idleFace = true) {
    lastIdle = idleFace !== false;
    const ctx = live();
    const favorites = parseFavorites(ctx.config?.favorites);
    if (musicOk === null && favorites.length && ctx.api?.musicStatus) {
      musicOk = 'pending';
      ctx.api
        .musicStatus()
        .then((status) => {
          musicOk = status?.available === true;
          refresh(lastIdle);
        })
        .catch(() => {
          musicOk = false;
        });
    }
    if (favorites.length) paint(favorites);
    const shown = lastIdle && favorites.length > 0 && musicOk === true;
    root.hidden = !shown;
    onShown?.(shown);
    return shown;
  }

  return { root, refresh };
}
