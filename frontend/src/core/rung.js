/**
 * The composition switch: which rung a tile stands on, from its own box.
 *
 * Contract §4 (DESIGN-LANGUAGE, "the tile contract"): composition is a
 * function of the tile's CONTENT box measured in `em` of the tile's OWN font,
 * never of the viewport, never of a pixel threshold. The em base is what makes
 * one partition answer every profile: the desk's tile font is 33px and the
 * wall's is 15, so a 240px gate that reads "roomy" on a wall reads "cramped"
 * at the desk and the gate can never be crossed there. Divided by the tile's
 * font, both panels are asking the same question.
 *
 * This is THE function. `src/widgets/base.js` stamps `data-rung`/`data-width`/
 * `data-shape` from it on every `createTile` root — today the old widgets the
 * window hosts in its sheets (people, the map, the calendar, the forecast,
 * the list, recipes, music), which is why it outlived the grid boards. Two
 * implementations of a partition is two partitions.
 *
 * Pure: no DOM, no globals, no measurement of its own. The caller measures
 * once (`contentBoxOf` in `core/fit.js`) and passes the numbers.
 */

/** The lower edge of each rung above `strip`, in em of the tile's own font. */
export const RUNG_BOUNDS_EM = Object.freeze({ card: 9, tall: 16, hero: 24 });

/** The three height cliffs, ascending — what `marginEm` measures distance to. */
export const HEIGHT_CLIFFS_EM = Object.freeze([9, 16, 24]);

/** Narrow below this many em of content width, wide at or above it. */
export const WIDE_EM = 20;

/** Width ÷ height at or above which a tile is `squat` rather than `square`. */
export const SQUAT_RATIO = 2;

const round3 = (n) => Math.round(n * 1000) / 1000;

/**
 * The rung, width class and shape bit of one measured content box.
 *
 * `null` when the box cannot be measured — an unlaid tile, a tab that is not
 * showing, jsdom, a zero font. "I cannot measure" must never read as a rung:
 * it is `overflowOf`'s doctrine one level up. A caller that stamps `null`
 * keeps the last honest answer instead of guessing a new one.
 *
 * @param {{contentHeightPx: number, contentWidthPx: number, fontPx: number}} box
 * @returns {{rung: 'strip'|'card'|'tall'|'hero', width: 'narrow'|'wide',
 *            shape: 'squat'|'square', hEm: number, wEm: number,
 *            marginEm: number, widthMarginEm: number} | null}
 */
export function rungOf({ contentHeightPx, contentWidthPx, fontPx } = {}) {
  const finite = (n) => typeof n === 'number' && Number.isFinite(n);
  if (!finite(contentHeightPx) || !finite(contentWidthPx) || !finite(fontPx)) return null;
  if (fontPx <= 0 || contentHeightPx < 0 || contentWidthPx < 0) return null;

  const hEm = contentHeightPx / fontPx;
  const wEm = contentWidthPx / fontPx;

  const rung = hEm < RUNG_BOUNDS_EM.card ? 'strip'
    : hEm < RUNG_BOUNDS_EM.tall ? 'card'
      : hEm < RUNG_BOUNDS_EM.hero ? 'tall'
        : 'hero';

  return {
    rung,
    width: wEm < WIDE_EM ? 'narrow' : 'wide',
    shape: hEm > 0 && wEm / hEm >= SQUAT_RATIO ? 'squat' : 'square',
    hEm,
    wEm,
    // How far the box may shrink in height before the tile changes face.
    marginEm: round3(Math.min(...HEIGHT_CLIFFS_EM.map((cliff) => Math.abs(hEm - cliff)))),
    // The same distance across the width cut.
    widthMarginEm: round3(Math.abs(wEm - WIDE_EM)),
  };
}
