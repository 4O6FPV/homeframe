/** The thermostat's mode strip and its label fit. Split out of `widgets/tier1.js`. */

import { el, icon as iconEl } from '../../core/dom.js';
import { ICONS } from '../../core/icons.js';

/**
 * Mode buttons built from the entity's *own* `hvac_modes`.
 *
 * A fixed list would offer "dry" on a furnace that cannot do it and omit
 * "heat_cool" from a heat pump that can — and a mode button that produces an
 * error is worse than no button.
 */
export function renderModes(refs, ctx) {
  if (ctx.config?.show_modes !== true) {
    refs.modes.replaceChildren();
    return;
  }
  const available = ctx.state?.attributes?.hvac_modes;
  if (!Array.isArray(available) || available.length < 2) {
    refs.modes.replaceChildren();
    return;
  }
  const current = ctx.state?.state;
  const signature = `${available.join(',')}|${current}`;
  if (refs.modes.dataset.signature === signature) return;
  refs.modes.dataset.signature = signature;

  refs.modes.replaceChildren(
    ...available.map((mode) => {
      const label = String(mode).replace(/_/g, ' ');
      return el('button', {
        class: ['hd-thermostat__mode', mode === current ? 'is-current' : null],
        attrs: {
          type: 'button',
          'aria-pressed': mode === current ? 'true' : 'false',
          // `title` alone is a tooltip, and a wall panel has no pointer to
          // hover with — so the only thing that ever read these buttons out
          // was a screen reader falling back to it. Name them properly.
          'aria-label': label,
          title: label,
        },
        children: [
          iconEl(MODE_ICONS[mode] ?? ICONS.temperature, { size: 18 }),
          // Hidden until the tile is wide enough to afford it (see the
          // container query in runtime.css). Always in the DOM so the visible
          // name and the accessible name can never disagree.
          el('span', { class: 'hd-thermostat__mode-label', text: label }),
        ],
        on: {
          click: (event) => {
            event.stopPropagation();
            refs.call('set_hvac_mode', { hvac_mode: mode });
          },
          pointerdown: (event) => event.stopPropagation(),
        },
      });
    }),
  );
  /* No fit call here. `update` ends with `root._fit?.reflow()` (see the
   * comment there: the chips were just rebuilt and that is a genuinely
   * different box, which is the case the re-entrancy guard at
   * `core/fit.js:299-310` exists to admit), and that reflow runs
   * `_fitPlan()`, which measures the labels at the head of the pass. */
}

/**
 * A state word fits whole or the chip falls back to its designed icon-only
 * form — never an ellipsis.
 *
 * "Heat" and "Heat cool" both truncating to "H…" was the measured failure:
 * the label used to key on the *aside's* width, but whether a word fits is a
 * question about the chip that holds it, and "Heat cool" does not fit an 85px
 * column however wide the aside around it is. CSS cannot ask "did this
 * overflow?", so each label is measured in the room its own chip actually
 * gave it, and a chip whose word will not fit whole drops the word — the icon
 * is the mode, the word was confirmation (`aria-label` keeps the name either
 * way, so the accessible name never depends on the layout).
 *
 * Synchronous, and called from the head of the thermostat's `_fitPlan`.
 * Reading `scrollWidth` forces the layout the measure needs, so a clipped
 * label is never actually shown — and doing it inside the fit pass rather
 * than a frame later is what lets the ladder measure a strip whose height has
 * already settled. It used to run in a rAF and then re-enter the fit pass
 * through an `onSettled` callback, which is the same answer arrived at one
 * frame late. Labels are measured with every chip un-marked first — a label
 * hidden by a previous pass reports zero width and could never earn its way
 * back when the tile grows.
 *
 * `overflows` is injectable for tests; jsdom's zero-width layout would
 * otherwise make the narrow case unreachable.
 */
export function applyModeLabels(modes, overflows = labelOverflows) {
  if (!modes) return;
  const chips = modes.querySelectorAll('.hd-thermostat__mode');
  for (const chip of chips) chip.classList.remove('is-icon-only');
  for (const chip of chips) {
    const label = chip.querySelector('.hd-thermostat__mode-label');
    if (label && overflows(label)) chip.classList.add('is-icon-only');
  }
}

/** Wider than the room the chip gave it (+1 forgives subpixel rounding). */
function labelOverflows(label) {
  return label.scrollWidth > label.clientWidth + 1;
}

/* `ICONS.thermometer` does not exist — the set calls it `temperature` — so
 * `heat_cool` and every `??` fallback here resolved to undefined, and an
 * undefined path draws a perfectly valid, perfectly invisible SVG. A heat pump
 * showed a blank fourth chip that toggled its mode when pressed. */
const MODE_ICONS = {
  off: ICONS.power,
  heat: ICONS.fire,
  cool: ICONS.snowflake,
  heat_cool: ICONS.autorenew,
  auto: ICONS.autorenew,
  dry: ICONS.waterPercent,
  fan_only: ICONS.fan,
};
