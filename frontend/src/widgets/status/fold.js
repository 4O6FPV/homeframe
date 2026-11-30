/**
 * The overflow fold: how many chips fit, and the rest counted in one. Split
 * out of `status.js`.
 */

import { setText } from '../../core/dom.js';

/**
 * How many chips fit, with the rest folded into one counted overflow chip.
 *
 * The strip must NEVER hide an exception silently (chrome doctrine: "chrome
 * that never lies") — the desk's strip was measured hard-cutting "Front Gate
 * open" 100% off-screen while claiming nothing. So chips that do not fit are
 * not clipped: they collapse into a single "+N more" chip that is itself
 * alert-toned whenever anything alert-toned is hidden behind it.
 *
 * Pure arithmetic over fed widths, because jsdom lays nothing out: the
 * measurement lives in the widget, the decision lives here where the
 * adversarial cases (one chip fits, none fit, all alert) can be pinned.
 *
 * `widths` is in consequence order — alerts first, then the categories most
 * consequential first — so the chips that survive are always the ones that
 * matter most, and the ones folded away are the least consequential tail.
 * Returns `{ visible, hidden }`: show the first `visible` chips, fold the
 * remaining `hidden` into the overflow chip. `visible: 0` is a legal answer
 * (a strip narrower than any chip shows only the counted fold — a count of
 * exceptions is the honest floor, an invisible exception is a lie).
 */
export function planChipRow(widths, { available, gap = 0, moreWidth = 0 } = {}) {
  const n = widths.length;
  if (n === 0) return { visible: 0, hidden: 0 };
  const sum = (k) => widths.slice(0, k).reduce((a, b) => a + b, 0);
  // Everything fits: no fold, no overflow chip.
  if (sum(n) + gap * (n - 1) <= available) return { visible: n, hidden: 0 };
  // Largest k where the first k chips plus the fold chip still fit.
  for (let k = n - 1; k >= 1; k -= 1) {
    if (sum(k) + moreWidth + gap * k <= available) return { visible: k, hidden: n - k };
  }
  return { visible: 0, hidden: n };
}

/**
 * Apply a fold plan to the rendered chips — exported so the fold's contract
 * can be tested with a fed plan, independent of layout.
 *
 * The overflow chip wears the loudest tone it is hiding: fold an alert chip
 * away and the "+N more" is itself alert-toned (critical included), so a
 * folded exception still changes the strip's colour from across the room.
 */
export function applyChipPlan(refs, plan) {
  const { chipEls = [], chipSpecs = [], more } = refs;
  chipEls.forEach((chip, index) => {
    chip.hidden = index >= plan.visible;
  });
  if (!more) return;
  if (!plan.hidden) {
    more.hidden = true;
    return;
  }
  const folded = chipSpecs.slice(plan.visible);
  const alert = folded.some((spec) => spec.tone === 'alert');
  const critical = folded.some((spec) => spec.critical);
  more.classList.toggle('hd-summary__chip--alert', alert);
  more.classList.toggle('hd-summary__chip--active', !alert);
  more.classList.toggle('is-critical', critical);
  setText(more, `+${plan.hidden} more`);
  more.hidden = false;
}

/**
 * The width a chip *wants*, not the width the seatbelt already squeezed it to.
 *
 * The fold's whole honesty rests on measuring the natural width and comparing
 * it to the room — but by the time `fitChips` measures, the CSS seatbelt
 * (`.hd-summary__chip { max-width: 100% }` + the label's ellipsis) has already
 * compressed every chip to fit its box. `offsetWidth` then reports a width that
 * "fits", `planChipRow` concludes nothing overflows, and the strip clips
 * "9 lights on" to "9.." while claiming it fit (RUNTIME-FIX #4).
 *
 * The label's `scrollWidth` is the width its text actually wants, untouched by
 * its own clipping; the chip's other parts (icon, chevron, padding, gaps) are
 * fixed and measure honestly as `offsetWidth - labelOffsetWidth` — PROVIDED
 * the chip itself is not being squeezed by its row. Under flex compression the
 * fixed parts shrink too (a 107px chip measured 34px on the phone with its
 * label at 3px), so `fitChips` measures with the row out of the squeeze. A
 * chip with no label (the fold chip itself is measured separately) falls back
 * to its box.
 *
 * Exported so the arithmetic can be pinned in jsdom, where every box is 0.
 */
export function naturalChipWidth(chip) {
  const label = chip?.querySelector?.('.hd-summary__chip-label');
  if (!label) return chip?.offsetWidth ?? 0;
  return chip.offsetWidth - label.offsetWidth + label.scrollWidth;
}

/**
 * Measure, plan, apply. Chips are revealed for the measurement and re-hidden
 * by the plan — this runs on rebuild and on resize, not per state batch.
 * Under jsdom every box measures 0 and the plan degenerates to "all fit",
 * which is the honest answer for an unlaid-out strip.
 *
 * Measured UNCOMPRESSED. The row is a flex row with `min-width: 0` on every
 * chip, so with all of them revealed for the measurement the squeeze has
 * already happened by the time `offsetWidth` is read: on the phone a 107px
 * "1 playing" chip reported 34px and the fold chip 34px, the plan concluded
 * one chip fit beside the fold, and the strip read `▷ ! ⌄ +4 mo` with the
 * fold cut off the end. `naturalChipWidth`'s fixed-parts arithmetic only holds
 * when the fixed parts themselves are not squeezed, so the row wears
 * `is-measuring` (runtime.css: `flex: none; max-width: none`) for the one
 * synchronous layout the reads force, and comes out of it before the plan is
 * applied — no frame paints in between. `try/finally`, because a measuring
 * pass that threw would leave the row unclipped forever.
 *
 * Exported so the measuring pass can be pinned in jsdom with boxes that
 * answer differently in and out of the class.
 */
export function fitChips(refs) {
  const { chips, chipEls = [], more } = refs;
  if (!chips || !more) return;
  if (!chipEls.length) {
    more.hidden = true;
    return;
  }
  for (const chip of chipEls) chip.hidden = false;
  more.hidden = false;
  if (!more.textContent) setText(more, `+${chipEls.length} more`);
  const styles = typeof getComputedStyle === 'function' ? getComputedStyle(chips) : null;
  const gap = Number.parseFloat(styles?.columnGap || styles?.gap || '') || 0;
  // The space the chips actually have is the bar minus the clock and the
  // weather context, not the live region's own width — the live region has
  // `margin-left:auto` and no max, so on a narrow held strip it overflows its
  // flex share and its clientWidth reports the *wanted* width, not the room.
  // The fold then under-folds and the strip clips "8 lights on" to "8 l…" with
  // a half-cut "+2 more" beside it (owner-reported). Measured against the bar,
  // the fold folds enough. Falls back to the old measure if the bar is absent
  // (jsdom, or a strip mounted outside its chrome).
  const bar = chips.closest?.('.hd-summary__bar');
  const barWidth = bar?.clientWidth ?? 0;
  const clockWidth = bar?.querySelector?.('.hd-summary__clock')?.offsetWidth ?? 0;
  const contextEl = bar?.querySelector?.('.hd-summary__context');
  const contextWidth = contextEl && contextEl.offsetParent !== null ? contextEl.offsetWidth : 0;
  const available = barWidth
    ? Math.max(0, barWidth - clockWidth - contextWidth - gap * 2)
    : (chips.parentElement?.clientWidth ?? 0);
  let widths;
  let moreWidth;
  chips.classList.add('is-measuring');
  try {
    widths = chipEls.map((chip) => naturalChipWidth(chip));
    moreWidth = more.offsetWidth;
  } finally {
    chips.classList.remove('is-measuring');
  }
  applyChipPlan(refs, planChipRow(widths, { available, gap, moreWidth }));
}
