/**
 * The control sheet — a detail screen now, no longer a bottom sheet.
 *
 * What this file used to implement was the v1 mechanism: a 78vh bottom sheet
 * with its own hardcoded scrim, its own × glyph and no back-stack, so opening
 * a second sheet destroyed the first and every caller hand-rolled
 * close-before-open. Half the panel, with the interesting controls under your
 * own hand.
 *
 * The house has one depth surface now — `detail/screen.js`'s full-page screen
 * — and everything that used to bottom-sheet rides it: the status strip's
 * three drill-ins, and the sheets the faces wave moved off the board face (a
 * fan's speed, a number's slider, a to-do list). They gain the suspend stack,
 * the labelled Back pill, the corner close, Escape and the backdrop for free,
 * and FR-R-5 is satisfied by the surface rather than by each caller
 * remembering.
 *
 * The API is unchanged, because a caller should not have to know what serves
 * it: open/close/isOpen, plus the `.hd-sheet` marker on the screen root so
 * anything addressing "the sheet" still finds it.
 */

import { el } from './dom.js';
import { openDetail } from '../detail/screen.js';

let openSheet = null;

/**
 * @param {object} options
 * @param {string} [options.title]
 * @param {HTMLElement[]} [options.children]
 * @param {HTMLElement} [options.origin] the chip or card this opened from, so
 *   the screen grows out of what was touched
 * @param {string} [options.domain] paints the screen in that domain's hue —
 *   the same stylesheet mapping the tiles use
 * @param {() => void} [options.onClose]
 */
export function openControlSheet({
  title = '',
  children = [],
  origin = null,
  domain = null,
  onClose = null,
} = {}) {
  closeControlSheet();

  const body = el('div', { class: 'hd-sheetbody', children });
  let record = null;
  const screen = openDetail({
    title: title || 'Controls',
    body,
    origin,
    onClose: () => {
      // Only clear the module's handle if this is still the sheet it points
      // at: a caller that opened a second one already replaced it.
      if (openSheet === record) openSheet = null;
      onClose?.();
    },
  });
  // The marker rides the screen root, so the whole surface — its header title
  // included — answers to `.hd-sheet`.
  screen.root.classList.add('hd-sheet');
  if (domain) screen.root.dataset.domain = domain;
  record = { close: screen.close };
  openSheet = record;
  return { overlay: screen.root, sheet: body };
}

export function closeControlSheet() {
  if (!openSheet) return;
  const record = openSheet;
  openSheet = null;
  // Closes *this* screen wherever it sits in the stack. A bigger surface
  // opened over it must not be the thing that dies instead — which is exactly
  // what "close whatever is on top" would do.
  record.close();
}
