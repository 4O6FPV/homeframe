/**
 * The window's kept pages (pages/window-open.js): the heavy pages of the house
 * menu (Meals, Recipes, Find music, Watch) built once and kept while their sheet
 * is closed: parked in the window on the Pi 5s, detached on the low tier (below).
 *
 * Built fresh on every open, each came up as an empty sheet, then "Loading the
 * meal plan…", then its content fading in, every time: tap → Meals painted at
 * +310 ms on the kitchen Pi 5, and the owner's word for it was "it flashes,
 * then settles" (2026-11-02). Kept, a reopen attaches the page as it was left
 * and refreshes its data under it; built in idle time, even the first open is.
 *
 * A kept page is `{ node, paint, destroy, refresh?, home? }`: `refresh()`
 * fetches again with the old content standing (stale-while-revalidate), and
 * `home()` puts transient UI back (the week, not a half-open planner). Both
 * come from the widget's face (`node._face`) when it offers them. Once shown or
 * built ahead it also has its own sheet (`frame`), and `shown` while that sheet
 * is the one on the glass.
 *
 * Parked sheets. Kept but detached, a page had never been drawn: its sheet's
 * rise paid style, layout and the page's whole first raster in its first frame
 * (DoEndRasterCHROMIUM 22-48 ms, 1-3 dropped frames opening Meals or Recipes on
 * the kitchen Pi 5, CDP trace 2026-11-02). Parked, a heavy page's sheet stays
 * in the document, laid out, painted and rastered, at opacity 0 under the
 * window; opening it is two class changes and a compositor animation.
 *
 * Why not just `opacity: 0`: Blink keeps painting an opacity-0 element that has
 * `will-change: opacity` (PaintLayerPainter::PaintedOutputInvisible), but cc
 * does not draw an effect whose screen opacity is exactly 0 unless an opacity
 * animation is already running on it (EffectTree::UpdateIsDrawn), and a layer
 * not drawn has no tile priorities (PictureLayerImpl::HasValidTilePriorities),
 * so nothing of it is rastered. So a parked sheet is "primed": drawn at opacity
 * 0.001 (under half a level of 8-bit colour: nothing on the glass) for a moment
 * in idle time until its tiles are in, then back to 0, which stops drawing it
 * but keeps the tiles: cc releases a hidden layer's tiles only under
 * `release_tile_resources_for_hidden_layers`, which Blink leaves off, or under
 * memory pressure (Chromium source, read 2026-11-02).
 */

/** How a closed heavy sheet waits: the one switch for an A/B on the glass.
 *  - 'primed':   parked at opacity 0, rastered in idle time (above): no cost per
 *                frame, the GPU memory of its tiles.
 *  - 'drawn':    parked at opacity 0.001 all the time: always rastered, but
 *                composited into every frame the window draws (an offscreen
 *                pass of the glass per parked sheet: viz redraws undamaged
 *                passes on Linux unless AllowUndamagedNonrootRenderPassToSkip).
 *  - 'detached': the page alone is kept, attached when its sheet opens (before
 *                2026-11-02; the low tier until 2026-11-28).
 *  - 'hidden':   the low tier's: parked in the document but never drawn or
 *                rastered (`content-visibility: hidden`, window.css), so its
 *                style and layout are kept and nothing of it costs a frame.
 *                Detached, every open of Find music on the desk Pi 3 laid the
 *                whole page out again (230 ms of layout in the tap's task) and
 *                every Back restyled it on its way out (CDP traces, 2026-11-28).
 *                Never primed: a raster ahead is a software raster there.
 *  `<html data-parking="…">` overrides it on a running panel, for the next close. */
export const PARKING = 'primed';
const PARKINGS = new Set(['primed', 'drawn', 'detached', 'hidden']);

export function parking() {
  const asked = globalThis.document?.documentElement?.dataset?.parking;
  if (PARKINGS.has(asked)) return asked;
  return currentTier() === 'low' ? 'hidden' : PARKING;
}

/** How many heavy sheets stay parked in the document, the open one included.
 *  A wide sheet is about 1730x970 px on the 1080p walls: ~6.7 MB of RGBA tiles,
 *  up to twice that with a scroller's prepaint, so five are ~35-70 MB of GPU
 *  memory. The Pi 3 desk (`data-tier='low'`) composites in software
 *  (`--disable-gpu`): its tiles are main memory out of 1 GB, and a 'drawn'
 *  sheet would be blended by the CPU every frame. It parks them 'hidden'
 *  (nothing drawn, no tiles: only the DOM and layout it keeps anyway), as many
 *  as it keeps. */
export function mountCap(tier, mode = parking()) {
  if (mode === 'detached') return 0;
  if (tier === 'low') return keepCap('low');
  // Five since the Cameras grid became a kept page (2026-11-28): the house
  // menu, Meals, Recipes, Watch and Cameras parked; the tile budget had room
  // to spare in every trace (had_enough_memory throughout).
  return 5;
}

/** How many pages a panel keeps. The Pi 3 desk (`data-tier='low'`) has 1 GB
 *  and one renderer process: it keeps the last three it opened (Find music,
 *  pinned, besides) and builds nothing ahead. Building two ahead there
 *  (2026-11-02) coincided with the desk's renderer crashing twice in an hour,
 *  after two days without one. Two were too few: the house menu is a kept
 *  page too, so with the menu open under Watch, Back dropped Watch at once
 *  and every House > Watch built it again (~2.5 s to its posters, desk,
 *  2026-11-28). Kept, a page costs its DOM and layout: parked hidden, no
 *  tiles (window-park.js). */
export function keepCap(tier) {
  return tier === 'low' ? 3 : 6;
}

/** Whether this panel builds the menu's pages before anybody asks for them.
 *  Not on a metered or slow connection either (a phone on mobile data, the
 *  browser's data saver): building ahead fetches the music library, the
 *  recipes and the posters nobody has asked for yet, megabytes of somebody's
 *  plan (UI sign-off, phone on 3G). Where the browser does not say (Safari
 *  has no navigator.connection, nor Save-Data), a wall builds ahead as before
 *  and a phone (`handheld`) does not: an iPhone on cellular, or in Low Data
 *  Mode, looks exactly like one on Wi-Fi to the page, and it fetched all three
 *  in its first seconds (WebKit phone check WK-5, 2026-12-01). */
export function prebuilds(tier, connection = globalThis.navigator?.connection, { handheld = false } = {}) {
  if (tier === 'low') return false;
  if (!connection) return !handheld;
  if (connection.saveData) return false;
  if (connection.type === 'cellular') return false;
  return !/(^|-)(2g|3g)$/.test(String(connection.effectiveType ?? ''));
}

export const currentTier = () => globalThis.document?.documentElement?.dataset?.tier ?? 'standard';

/** Kept pages by key, least recently used first; past `cap()` the oldest goes. */
export function createKeep({ cap = () => keepCap(currentTier()) } = {}) {
  const pages = new Map();

  const drop = (key) => {
    const page = pages.get(key);
    pages.delete(key);
    // Its sheet, parked or not, goes with it (through its layer, core/layer.js).
    const gone = page?.frame?.overlay ?? page?.node;
    // Gone for good: no scroll offsets to keep (reading them is a forced
    // layout of the whole page, a hidden one's too).
    if (gone?._layer) gone._layer.detach({ keepScroll: false });
    else gone?.remove();
    page?.unobserve?.();
    try {
      page?.destroy?.();
    } catch (error) {
      console.error(`homeframe: kept page "${key}" failed to stop`, error);
    }
  };

  function trim(keepKey = null) {
    const limit = Math.max(0, cap());
    for (const [key, page] of pages) {
      if (pages.size <= limit) break;
      // Never the page on the glass: it goes when its sheet has gone; never
      // a pinned one (Find music: window-open.js musicPage); never the one
      // just put. On the desk (two kept) with Find music pinned and the house
      // menu shown, the oldest droppable was the page just built: it was
      // dropped as it was put, openKept found nothing, built it again, and
      // round they went (House > Watch hung the desk for 8-17 s, then threw).
      if (page.shown || page.pinned || key === keepKey) continue;
      drop(key);
    }
  }

  return {
    has: (key) => pages.has(key),
    /** The page, its place in the order unchanged. */
    peek: (key) => pages.get(key) ?? null,
    /** The page, now the most recently used; null when it is not kept. */
    take(key) {
      const page = pages.get(key);
      if (!page) return null;
      pages.delete(key);
      pages.set(key, page);
      return page;
    },
    put(key, page) {
      if (pages.has(key) && pages.get(key) !== page) drop(key);
      pages.delete(key);
      pages.set(key, page);
      trim(key);
      return page;
    },
    trim,
    /** Everything kept stops: the window's own teardown (pages/window.js). */
    clear() {
      for (const key of [...pages.keys()]) drop(key);
    },
    keys: () => [...pages.keys()],
    get size() {
      return pages.size;
    },
  };
}
