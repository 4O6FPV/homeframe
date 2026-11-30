/**
 * Music mode — how much of it this surface can carry.
 *
 * Keyed by what the surface can do, never by its name. The signals are the
 * ones the runtime already publishes:
 *
 *   - the performance tier (`data-tier` on <html>, core/tier.js): the
 *     profile's label, stepped down by the panel's own measured frame rate;
 *   - held (`data-held` on the canvas, runtime/renderer.js): a phone or a
 *     tablet in a hand, whose GPU and viewport are a browser's;
 *   - the viewport itself, and `prefers-reduced-motion`.
 *
 * Three layouts:
 *
 *   full     big art, controls, rooms, and the queue/search/playlists panel
 *            standing beside (or below) them. Tablets, phones, large panels.
 *   compact  smaller art, no blurred backdrop, fewer animations; the queue,
 *            the rooms' sliders, search and playlists one tap away instead of
 *            standing. Small or low-power panels.
 *   minimal  now playing, play/pause/skip and the volume — a low-tier panel
 *            on a small screen, which cannot afford more.
 *   phone    a phone in a hand, at any tier: an app's player. Now playing
 *            fits the glass with nothing to scroll (the art gives way first),
 *            under a compact head (close, the rooms as one chip, a menu with
 *            End music mode) and over a tab bar: up next, rooms, search and
 *            playlists each take the screen's middle and scroll there alone.
 *            The wall layouts squeezed onto a 390 px phone put the transport
 *            below the fold, the End button off the right edge and the queue's
 *            titles at "T.." (2026-11-28).
 *
 * The blurred-art backdrop is the heavy effect: a full-screen filtered layer
 * is what a weak Pi composites worst (Chromium's renderer limits), so it is on
 * only where the tier says frosted surfaces are fine, or on held glass.
 *
 * The e-ink panels do not run this frontend at all — the server draws their
 * faces as images (backend eink/) — so there is no e-ink tier here.
 */

/** Below this short side a wall panel is a small panel (800x480 and the like). */
export const SMALL_SHORT_SIDE = 520;

/** Below this height (in `--hd-scale` units) a landscape screen takes the compact layout. */
export const SHORT_LANDSCAPE = 600;

/** How much bigger music mode draws on large wall glass (see `zoom`). */
export const WALL_ZOOM = 1.3;

export function musicModeTier({ tier = 'standard', held = '', width = 1280, height = 800, scale = 1, reducedMotion = false } = {}) {
  // Everything is drawn `--hd-scale` times bigger: the screen's room is its
  // size in those units. The living room tablet (1280x800 at 1.5) has the room
  // of an 853x533 screen; judged at its pixel size it got the two-column full
  // layout, the transport cut in half and the volume and room chips below the
  // glass (2026-11-27).
  const k = Number.isFinite(scale) && scale > 0 ? scale : 1;
  const w = width / k;
  const h = height / k;
  const shortSide = Math.min(width, height);
  let layout;
  if (held === 'phone') {
    // Its own layout at every tier: a phone that measured itself down is still a phone.
    return { layout: 'phone', backdrop: tier !== 'low', motion: tier !== 'low' && !reducedMotion, columns: 1, zoom: 1 };
  }
  if (held) layout = tier === 'low' ? 'compact' : 'full';
  else if (tier === 'low') layout = shortSide < SMALL_SHORT_SIDE ? 'minimal' : 'compact';
  else layout = shortSide < SMALL_SHORT_SIDE ? 'compact' : 'full';
  // A short landscape screen in those units: the art beside the title, the
  // panel one tap away (compact), rather than a column the transport falls off.
  if (layout === 'full' && w > h && h < SHORT_LANDSCAPE) layout = 'compact';
  const backdrop = layout === 'full' && tier !== 'low' && (tier === 'high' || Boolean(held));
  const motion = tier !== 'low' && !reducedMotion;
  // Two columns where there is width for the art beside the panel.
  const columns = layout === 'full' && w >= 900 && w > h * 1.05 ? 2 : 1;
  /* A wall is read from across the room, not from a hand: on large glass the
   * screen is drawn bigger (the kitchen's 15" 1080p reads its rows at arm's
   * length; at the board's own size they were a tablet's 16px). */
  const zoom = !held && width >= 1600 && height >= 900 ? WALL_ZOOM : 1;
  return { layout, backdrop, motion, columns, zoom };
}

/** The signals, read from the document as the runtime left them. */
export function readSurface(win = globalThis.window) {
  const doc = win?.document;
  const reduced = (() => {
    try {
      return Boolean(win?.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
    } catch {
      return false;
    }
  })();
  return {
    tier: doc?.documentElement?.dataset?.tier || 'standard',
    held: doc?.querySelector?.('.hd-canvas')?.dataset?.held || '',
    width: win?.innerWidth || 1280,
    height: win?.innerHeight || 800,
    scale: (() => {
      try {
        const value = parseFloat(win.getComputedStyle(doc.documentElement).getPropertyValue('--hd-scale'));
        return Number.isFinite(value) && value > 0 ? value : 1;
      } catch {
        return 1;
      }
    })(),
    reducedMotion: reduced,
  };
}
