/**
 * The music page, loaded on demand: the library and search (pages/music.js)
 * and the same face opened as a detail screen (detail/music.js).
 *
 * A person opens it (the window's Find music, a speaker card's or a player
 * screen's search), or a board gives it a Media tab; no screen needs it to
 * draw its first page in the common case. So its code is a chunk of its own
 * (./music-loaded.js), out of the start-up bundle (NFR-2, core/lazy.js) and
 * fetched ahead in idle time after the first paint.
 *
 * What stays here is what the board needs before then: the widget's entry in
 * the registry, a stand-in for a music page drawn before the chunk is in
 * (widgets/on-demand.js), and the door to the search screen, which waits for
 * the chunk when a tap beats it. The window never draws a stand-in: its Find
 * music waits for the chunk instead (`musicPart`, window-open.js openKept).
 */

import { busyUntil, lazyPart } from '../core/lazy.js';
import { onDemandWidget } from '../widgets/on-demand.js';
import { ownsPage } from './music/model.js';

export const musicPart = lazyPart('music', () => import('./music-loaded.js')
  // Its stylesheet with it (music-loaded.css): in before the first page is drawn.
  .then(async (module) => { await module.styles(); return module; }));

/**
 * The registry's entry. `system` rather than `entity`: it is about the board's
 * speakers rather than about one entity somebody picked, so it has no place in
 * the entity picker and no `supportedDomains` to declare.
 */
export const MUSIC_WIDGET = {
  type: 'music',
  displayName: 'Music',
  category: 'system',
  description: 'Search the library and choose where it plays. Fills the page when it is alone on one.',
  // Wide and tall by default: this is a page, and authoring it at tile size is
  // almost never what somebody means.
  defaultSize: { w: 24, h: 14 },
  minSize: { w: 6, h: 6 },
  configSchema: [],
  /* Its subject is the board's speakers, which its config (empty) never
   * names — so the renderer's entity index had nothing to file it under and
   * it was never in a state flush. The chips' "Playing" marks and the hero's
   * eyebrow only ever moved on a remount. Same convention as the status
   * strip (`DashboardRenderer.sweepers`): flushed on every batch, and
   * `update` compares before it paints. */
  watchesEverything: true,
};

/** The widget as the runtime registers it: the page once its code is in, until then its empty card. */
const musicWidget = onDemandWidget({
  meta: MUSIC_WIDGET,
  part: musicPart,
  pick: (module) => module.musicWidget,
  // The page's own root (pages/music.js): a container of controls, never a pressed card.
  tile: { subject: 'none', header: false, extraClass: ['hd-tile--has-controls', 'hd-musiccard'] },
  mark: (root, ctx) => {
    root.dataset.ownPage = ownsPage(ctx.dashboard, ctx.pageId, ctx.widgetId) ? 'true' : 'false';
  },
});

export default musicWidget;

/** The search asked for while the chunk loads: the last one wins. */
let waiting = null;

/**
 * Open the music face as a detail screen (same signature as detail/music.js
 * `openMusicSearch`). Returns the screen when it opened now, null when it
 * waits for its code: the control it came from is marked busy until then.
 */
export function openMusicSearch(ctx, options = {}) {
  if (musicPart.loaded) return musicPart.loaded.openMusicSearch(ctx, options);
  const first = waiting === null;
  waiting = [ctx, options];
  if (first) {
    const loading = musicPart.load().then((module) => {
      const asked = waiting;
      waiting = null;
      if (asked) module.openMusicSearch(...asked);
    }, (error) => {
      waiting = null;
      console.error('homeframe: the music screen could not be loaded', error);
    });
    busyUntil(options.origin, loading);
  }
  return null;
}
