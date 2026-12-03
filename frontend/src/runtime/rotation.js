/**
 * The page turned in the browser: the fallback for a screen whose own system
 * cannot turn its picture (a plain browser screen, another kiosk app), from
 * the screen's Rotation row in the admin (backend models/rotation.py).
 *
 * The server decides who turns it: a Pi's agent turns the display itself and
 * the tablet app sets Android's orientation, so their pages are told nothing
 * (hello's `rotation` is null). Here it is one attribute on the document,
 * `data-rotate`, and the rules in runtime/css/board/rotation.css.
 */

/** wlroots' output transforms, by kanshi's and wlr-randr's names. */
export const TRANSFORMS = Object.freeze([
  'normal', '90', '180', '270', 'flipped', 'flipped-90', 'flipped-180', 'flipped-270',
]);

/**
 * Turn the page by `transform` (one of TRANSFORMS; null or "normal" for
 * none). Anything else turns nothing.
 *
 * @param {string|null|undefined} transform
 * @param {{doc?: Document}} [options]
 * @returns {string|null} what the page is turned by now
 */
export function applyRotation(transform, { doc = document } = {}) {
  const root = doc?.documentElement;
  if (!root) return null;
  const turned = typeof transform === 'string' && transform !== 'normal' && TRANSFORMS.includes(transform)
    ? transform
    : null;
  if (turned) root.dataset.rotate = turned;
  else delete root.dataset.rotate;
  return turned;
}
