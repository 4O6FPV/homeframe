/**
 * The status strip — what is not at rest, and nothing else.
 *
 * This is the one element every mature home dashboard has and ours did not.
 * Apple Home puts it under the title ("3 lights on, Front door unlocked");
 * Google Home puts it across the top of the Favourites view; the Echo Show
 * rotates it through the ambient screen. It is the same idea in all three: the
 * grid below tells you the state of everything, and this tells you the state of
 * the *house*, so that walking past the panel is enough.
 *
 * Two rules make it work, and breaking either turns it back into decoration:
 *
 *   1. **It reports exceptions, not inventory.** A strip that always reads
 *      "12 lights · 6 blinds · 4 locks" is a second copy of the grid, and you
 *      stop reading it within a day. This one is silent about anything that is
 *      already where it should be, so a chip appearing *means something*.
 *
 *   2. **Every chip is a control.** "3 lights on" that cannot turn them off is
 *      a nag. Tapping a chip opens the sheet holding those exact entities, with
 *      the obvious bulk action ("Turn all 3 off") as its first button — so the
 *      thing you read the strip to find out and the thing you want to do about
 *      it are one tap apart.
 *
 * Order is by consequence, not by count: an unlocked door outranks a lamp
 * however many lamps there are. That ordering is the whole reason to read the
 * strip left-to-right and stop when you are satisfied.
 *
 * Alerts sit in front of all of it, and are the one thing here the strip does
 * not work out for itself. A category answers "is this on?"; an alert answers
 * "has this been wrong for long enough to matter?", which is a state *plus a
 * duration* and so belongs to whoever holds the clock — the server. See
 * `core/alerts.js`. They are additive and silent: no alerts, no chip, and the
 * strip reads exactly as it did before.
 *
 * The strip lives in `widgets/status/`, one module per concern — its
 * vocabulary, the unresponsive clock, the alerts, the sheets, the fold, the
 * chrome, and the widget that ties them together. This module is its front
 * door, so the system widgets and the tests keep importing from one place.
 */

import { statusWidget } from './status/widget.js';

export { statusWidget };
export default statusWidget;

export {
  RESTING_UNAVAILABLE_DOMAINS,
  UNRESPONSIVE_AFTER_MS,
  unresponsiveAfter,
  unresponsiveEnabled,
  unresponsiveEntities,
  unresponsiveLabel,
  unresponsiveSkipDomains,
} from './status/unresponsive.js';
export { summarise } from './status/summary.js';
export { applyChipPlan, fitChips, naturalChipWidth, planChipRow } from './status/fold.js';

/** Exported for the tests and for anything that wants the same vocabulary. */
export { CATEGORIES, DEFAULT_CATEGORIES } from './status/categories.js';
export { alertPhrase, phrase } from './status/summary.js';
