/**
 * The panel's size, where the design tokens can see it (runtime/index.js):
 * the profile's scale and the smallest control it may draw, both set on the
 * document element so every derived token recomputes.
 */

/**
 * Put the profile's scale where the design tokens can see it.
 *
 * `--hd-touch-min`, the fonts, the radii and the padding are all declared at
 * `:root` as `calc(<px> * var(--hd-scale))`. A custom property is substituted
 * where it is *declared*, so those resolve against `:root`'s own `--hd-scale`
 * — which is 1 — and what inherits down the tree is the already-computed
 * `44px`. The renderer sets the real scale on the canvas, below the point
 * where the arithmetic has already happened.
 *
 * So `profile.scale` had never moved a touch target, a font or a padding on
 * any panel. Only rules spelling out `var(--hd-scale)` on the element itself
 * ever scaled — which is why a 7-inch desk panel at scale 2.2 had comfortably
 * large tile icons and a 48px play button in its dock.
 *
 * Setting it on the document element overrides the `:root` declaration so
 * every derived token recomputes. Done here rather than in the renderer,
 * because the builder shares that code and must not rescale the admin's own
 * chrome to whatever profile is being previewed.
 */
export function applyScale(scale) {
  const value = Number(scale);
  if (!Number.isFinite(value) || value <= 0) return;
  document.documentElement.style.setProperty('--hd-scale', String(value));
}

/**
 * The smallest control this panel may draw, in its own pixels.
 *
 * The stylesheet's default is `calc(44px * var(--hd-scale))` — a count of pixels
 * multiplied by a number somebody chose. The design language is explicit that
 * this is the wrong unit: "44px on a 15in 1080p panel and 44px on a 5in 800x480
 * are wildly different objects. The unit is millimeters of glass: ~9mm minimum,
 * resolved per panel from its declared physical size."
 *
 * The server derives it from the profile's diagonal, so this only has to apply
 * it. Absent — a profile nobody has measured — the stylesheet default stands and
 * the panel behaves exactly as it did.
 */
export function applyTouchMin(touchMinPx) {
  const value = Number(touchMinPx);
  if (!Number.isFinite(value) || value <= 0) return;
  document.documentElement.style.setProperty('--hd-touch-min', `${Math.round(value)}px`);
}
