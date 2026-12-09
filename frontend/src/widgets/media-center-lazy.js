/**
 * The media center, loaded on demand: something to watch (./media-center.js:
 * Plex search and New on Plex, play on a TV, an Overseerr request).
 *
 * A person opens it (the window's Watch), or a board gives it a card on a
 * Media tab. Its code is a chunk of its own, out of the start-up bundle
 * (NFR-2, core/lazy.js) and fetched ahead in idle time after the first paint.
 *
 * What stays here is what the board needs before then: the widget's entry in
 * the registry (its name, sizes and settings, for the builder's palette too)
 * and a stand-in for a card drawn before the chunk is in (./on-demand.js).
 * The window never draws a stand-in: its Watch waits for the chunk instead
 * (`mediaCenterPart`, pages/window-open.js openKept).
 */

import { lazyPart } from '../core/lazy.js';
import { onDemandWidget } from './on-demand.js';

export const mediaCenterPart = lazyPart('media center', () => import('./media-center.js')
  // Its stylesheet with it (media-center.css): in before the first card is drawn.
  .then(async (module) => { await module.styles(); return module; }));

/** The registry's entry. */
export const MEDIA_CENTER_WIDGET = {
  type: 'media-center',
  displayName: 'Media center',
  category: 'system',
  defaultSize: { w: 8, h: 6 },
  minSize: { w: 4, h: 3 },
  configSchema: [
    { key: 'name', type: 'text', label: 'Title', default: 'Media' },
    // The player whose browse tree is the Plex library. Any Plex media_player
    // works; HA holds the credential, we only relay the tree.
    { key: 'entity_id', type: 'entity', label: 'Browse Plex via',
      domains: ['media_player'] },
    // Where "play on…" may send things. The office TV goes here as its
    // media_player; its power stays with the Harmony hub.
    { key: 'cast_targets', type: 'entity-list', label: 'Play on (TVs & speakers)',
      domains: ['media_player'] },
    { key: 'show_recent', type: 'boolean', label: 'Show recently added', default: true },
    // The cold-start face: Music Assistant favorites, one tap from rest. Same
    // mechanism as the media tile's idle face — see widgets/favorites.js.
    { key: 'favorites', type: 'text', label: 'Favorites (Name=MA uri, comma-separated)' },
    { key: 'music_player', type: 'text', label: 'Music Assistant player (override)' },
  ],
};

/** The widget as the runtime registers it: the card once its code is in, until then its empty tile. */
const mediaCenterWidget = onDemandWidget({
  meta: MEDIA_CENTER_WIDGET,
  part: mediaCenterPart,
  pick: (module) => module.default,
  // The card's own root (./media-center.js): a container of controls, never a pressed card.
  tile: { subject: 'none', header: false, extraClass: ['hd-tile--has-controls', 'hd-mc'], domain: 'media_player' },
});

export default mediaCenterWidget;
