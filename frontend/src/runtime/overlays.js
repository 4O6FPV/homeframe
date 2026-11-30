/**
 * Reactive overlays on the panel — FR-R-2, FR-R-5.
 *
 * The panel executes directives; it does not decide them. What it *does* own is
 * the guarantee that FR-R-5 makes:
 *
 *   "An overlay/context switch MUST NEVER trap the panel; dismissal and
 *    screensaver/backlight always win. Adversarial: fire 100 overlapping
 *    overlays; the panel remains interactive and the screensaver still engages."
 *
 * That is enforced structurally rather than by care:
 *
 *   1. **There is exactly one overlay slot.** A new popup replaces the current
 *      one rather than stacking. 100 overlapping popups therefore leave one
 *      element, not 100 — and no depth of nesting to escape from.
 *   2. **Every overlay has at least two exits**: a tap anywhere on the backdrop,
 *      and a timer that always exists. A directive with a missing or absurd
 *      duration gets the default; a directive cannot ask for "no dismissal".
 *   3. **The overlay never covers the whole viewport edge-to-edge** and never
 *      captures keyboard focus permanently, so the screensaver's own input
 *      handling continues to see events.
 *
 * §6½'s lesson from the disabled bedroom wallpanel blackout is the reason for
 * all three: an overlay that could not be dismissed is exactly why the previous
 * setup was turned off.
 */

import { NAME, el } from '../core/dom.js';
import { getSurfaceManager } from '../core/surface-manager.js';

/** Bounds a directive's duration into something a human can actually escape. */
const MIN_DURATION_MS = 1000;
const MAX_DURATION_MS = 5 * 60 * 1000;
const DEFAULT_DURATION_MS = 30_000;

export class OverlayHost {
  /**
   * @param {HTMLElement} mountPoint
   * @param {object} options
   * @param {(instance: object, context: object) => HTMLElement} options.renderWidget
   * @param {() => object} options.context
   */
  constructor(mountPoint, { renderWidget, context, manager = getSurfaceManager() }) {
    this._mount = mountPoint;
    /* The slot is one entry with the arbiter (core/surface-manager.js): a popup
     * is in front of a detail screen someone opened (it used to land under it),
     * never lands under a held finger, is covered by an alert or an alarm and
     * handed back, and Back dismisses it like a tap on its backdrop. */
    this._manager = manager;
    this._handle = null;
    this._renderWidget = renderWidget;
    this._context = context;

    // One slot. This is the structural half of FR-R-5.
    this._current = null;
    this._timer = null;
    this.dismissedCount = 0;
    this.shownCount = 0;
  }

  /** FR-R-2: pop up a widget, dismissible by tap and/or timeout. */
  showPopup(directive) {
    this.dismiss({ silent: true });

    const widget = directive.widget ?? {};
    const duration = clampDuration(directive.duration);

    let body;
    try {
      body = this._renderWidget(widget, this._context());
    } catch (error) {
      console.error('homeframe: overlay widget failed to render', error);
      body = el('div', { class: 'hd-tile hd-tile--broken', text: 'Widget failed to render' });
    }

    const close = el('button', {
      class: 'hd-overlay__close',
      attrs: { type: 'button', 'aria-label': 'Dismiss' },
      text: '✕',
      on: { click: () => this.dismiss() },
    });

    const panel = el('div', {
      class: 'hd-reactive',
      attrs: { role: 'dialog', 'aria-label': directive.label ?? 'Alert' },
      children: [close, body],
    });

    const overlay = el('div', {
      class: 'hd-overlay hd-overlay--reactive',
      dataset: { ruleId: directive.rule_id ?? '' },
      children: [panel],
      on: {
        // A tap anywhere outside the panel dismisses. `dismiss_on: 'timeout'`
        // is honoured as *also* allowing tap, never as forbidding it — a
        // directive cannot ask for an inescapable overlay.
        click: (event) => {
          if (event.target === overlay) this.dismiss();
        },
      },
    });

    this._current = { overlay, ruleId: directive.rule_id ?? null };
    this._claim(overlay, 'popup');
    this.shownCount += 1;

    // The timer always exists, whatever the directive asked for.
    this._timer = setTimeout(() => this.dismiss(), duration);

    return overlay;
  }

  /** FR-R-2 "button mode": offer rather than interrupt. */
  showButton(directive, onActivate) {
    this.dismiss({ silent: true });

    const button = el('button', {
      class: 'hd-reactive-button',
      attrs: { type: 'button', ...NAME },
      text: directive.label ?? 'View',
      on: {
        click: () => {
          this.dismiss();
          onActivate?.(directive);
        },
      },
    });

    const holder = el('div', {
      class: 'hd-reactive-button__holder',
      dataset: { ruleId: directive.rule_id ?? '' },
      children: [button],
    });

    this._current = { overlay: holder, ruleId: directive.rule_id ?? null };
    this._claim(holder, 'notice');
    this.shownCount += 1;
    // A button is unobtrusive, but it still expires — an offer from an hour
    // ago is noise.
    this._timer = setTimeout(() => this.dismiss(), clampDuration(directive.duration));
    return holder;
  }

  /** On the glass when the arbiter says so (at once, unless a finger is down or a slide runs). */
  _claim(node, layer) {
    const place = () => {
      node.style.visibility = '';
      node.removeAttribute('inert');
      if (!node.isConnected) this._mount.appendChild(node);
    };
    if (!this._manager?.request) {
      place();
      return;
    }
    const handle = this._manager.request({
      key: 'classic-overlay',
      layer,
      show: place,
      resume: place,
      suspend: () => {
        node.style.visibility = 'hidden';
        node.setAttribute('inert', '');
      },
      back: () => {
        this.dismiss();
        return true;
      },
      onEnd: (reason) => {
        if (this._handle !== handle) return;
        this._handle = null;
        if (reason !== 'replaced') this.dismiss({ silent: true });
      },
    });
    this._handle = handle;
  }

  dismiss({ silent = false } = {}) {
    const handle = this._handle;
    this._handle = null;
    handle?.end();
    if (this._timer !== null) {
      clearTimeout(this._timer);
      this._timer = null;
    }
    if (!this._current) return null;

    const { overlay, ruleId } = this._current;
    overlay.remove();
    this._current = null;
    if (!silent) this.dismissedCount += 1;
    return ruleId;
  }

  get isShowing() {
    return this._current !== null;
  }

  get activeCount() {
    // Always 0 or 1 — the invariant FR-R-5 depends on.
    return this._current ? 1 : 0;
  }

  destroy() {
    this.dismiss({ silent: true });
  }
}

function clampDuration(seconds) {
  const ms = Number(seconds) * 1000;
  if (!Number.isFinite(ms) || ms <= 0) return DEFAULT_DURATION_MS;
  return Math.min(MAX_DURATION_MS, Math.max(MIN_DURATION_MS, ms));
}

export { clampDuration };
