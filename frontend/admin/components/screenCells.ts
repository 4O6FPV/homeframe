/**
 * The cells a wall's row and a TV's row share in the Screens list, so the two
 * kinds of screen read alike. In cards (`data-cards`, set by the kit's Table)
 * the name comes first, then the verdict across the card without a label (its
 * chip says what it is), then the pickers.
 */

/** The verdict and its evidence: wide enough that the sentence wraps at a readable measure. */
export const STATUS_CELL =
  'min-w-60 max-w-96 in-data-cards:order-[-1] in-data-cards:col-span-full in-data-cards:max-w-none in-data-cards:min-w-0 in-data-cards:before:content-none';

/** The sentence under the verdict chip. */
export const STATUS_SENTENCE = 'mt-2xs block max-w-[38ch] text-xs leading-[1.45] text-ink-2';

/** The diagnostics line under a screen's name. */
export const NUMBERS = 'hda-table__meta hda-panels-numbers tabular-nums';

/** Two everyday actions and "More…": one line, right-aligned; in a card, at its foot. */
export const ACTIONS = 'hda-table__actions ml-auto flex-nowrap whitespace-nowrap in-data-cards:ml-0 in-data-cards:flex-wrap in-data-cards:justify-start';

/** The first cell, the screen's name: first in a card too. */
export const NAME_CELL = 'in-data-cards:order-[-2]';
