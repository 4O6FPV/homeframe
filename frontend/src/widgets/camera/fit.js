/**
 * Camera — crop or letterbox: the aspect classifier that decides how a frame
 * sits in the box the tile was given.
 */

/**
 * Below this box aspect (width / height) the picture letterboxes instead of
 * cropping.
 *
 * A 1-col tile on the kitchen board is 229x503 — aspect 0.46 — while every
 * camera ships 16:9. `object-fit: cover` on that box keeps ~26% of the
 * frame's horizontal field of view: a driveway camera that crops out the
 * driveway. Below this threshold `contain` shows the whole frame on the
 * card's own ground; above it, `cover` still fills the box edge to edge.
 *
 * Below ~16:9 rather than at it because a mildly-squarer box cropping a
 * little is fine — it is the portrait-ish boxes that destroy the subject.
 *
 * Two thresholds, not one. The kitchen's Cameras tab measured its tiles at
 * aspect 1.19971 — three ten-thousandths under a single 1.2 threshold — so a
 * subpixel relayout flipped entire rows between contain and cover, and the
 * whole tab letterboxed on shapes that were meant to read as ~16:9. A box
 * enters `contain` only when it is clearly portrait-ish (below 1.15) and
 * returns to `cover` only when it is clearly wide (1.25 and above); between
 * the two it keeps whichever mode it already had, so the knife edge has no
 * blade. Now that the layout engine renders authored proportions true, a card
 * authored ~16:9 lands well clear of both.
 *
 * And the honesty is symmetric. The lower bound alone left the OVER-wide
 * boxes cropping with a clear conscience: a bedroom strip at 2.425:1 with
 * `cover` on a 16:9 source keeps 73% of the vertical field of view — the
 * top and bottom 27%, where a face or a package on the ground lives, simply
 * gone. Above ~2.4 (16:9 × 1.35, the same tolerance the lower bound allows)
 * the picture letterboxes on the card's own ground instead, with the same
 * hysteresis band so the upper knife edge has no blade either.
 */
export const CONTAIN_BELOW_ASPECT = 1.15;
export const COVER_ABOVE_ASPECT = 1.25;
export const CONTAIN_ABOVE_ASPECT = 2.45;
export const COVER_BELOW_ASPECT = 2.35;

/**
 * 'cover' or 'contain' for a frame box — the aspect classifier, separated
 * from the ResizeObserver that feeds it so it can be tested with fed
 * dimensions (jsdom lays nothing out and has no ResizeObserver).
 *
 * `current` is the mode the tile is in now, and inside the hysteresis band it
 * is the answer — see the threshold pair above.
 *
 * A zero or unmeasurable box says `cover`: that is a tile that has not been
 * laid out yet, and `cover` is the state it mounted with.
 */
export function frameFit(width, height, current = 'cover') {
  if (!(width > 0) || !(height > 0)) return 'cover';
  const aspect = width / height;
  if (aspect < CONTAIN_BELOW_ASPECT) return 'contain';
  if (aspect > CONTAIN_ABOVE_ASPECT) return 'contain';
  if (aspect >= COVER_ABOVE_ASPECT && aspect <= COVER_BELOW_ASPECT) return 'cover';
  return current === 'contain' ? 'contain' : 'cover';
}
