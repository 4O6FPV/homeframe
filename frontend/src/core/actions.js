/**
 * Action model — FR-W-5, FR-SEC-5.
 *
 * tap / hold / double_tap → toggle | more-info | call-service | navigate | url
 * | none, with optional confirmation.
 *
 * One detail that matters more than it looks: distinguishing a tap from the
 * first half of a double-tap requires *waiting* to see whether a second tap
 * arrives, which makes every tap feel laggy. So the wait only happens when a
 * double_tap action is actually configured. On the overwhelming majority of
 * widgets — which have no double_tap — a tap fires immediately. Touch latency
 * is the difference between a panel that feels native and one that feels like
 * a web page.
 */

import { el, replaceChildren, safeUrl } from './dom.js';
import { DRAG_THRESHOLD_PX } from './dragcontrol.js';

/* 450, the artifact's hold_duration_ms (interactions.tap_hold_semantics). */
const HOLD_MS = 450;
const DOUBLE_TAP_WINDOW_MS = 250;
/**
 * Movement at or past this is a scroll or a drag, not a tap.
 *
 * The drag layer's own threshold, on purpose — one gesture, one meaning
 * (interactions.tap_hold_semantics). This used to be its own 10 while
 * `attachDragLevel` engaged at 8, so an 8-10px move on a light tile committed
 * a brightness AND toggled the light on release. Sharing the constant makes
 * the boundary exact: below it a tap, at or past it a drag, never both.
 */
const MOVE_TOLERANCE_PX = DRAG_THRESHOLD_PX;

/**
 * Services that turn a thing on/off, by domain, for the `toggle` action.
 *
 * Domain-specific services are preferred over `homeassistant.toggle` because
 * that is what HA's own frontend calls and what appears in the logbook and
 * automation traces — `homeassistant.toggle` works but reads as an oddity when
 * you are debugging why a light changed. The generic call remains the fallback
 * for domains not listed here, which is what keeps a brand-new domain
 * controllable on day one (FR-W-3's spirit).
 */
const TOGGLE_SERVICE = {
  light: () => 'toggle',
  switch: () => 'toggle',
  input_boolean: () => 'toggle',
  fan: () => 'toggle',
  siren: () => 'toggle',
  humidifier: () => 'toggle',
  lock: (state) => (state?.state === 'locked' ? 'unlock' : 'lock'),
  cover: (state) => (state?.state === 'open' || state?.state === 'opening' ? 'close_cover' : 'open_cover'),
  media_player: () => 'media_play_pause',
  vacuum: (state) => (state?.state === 'cleaning' ? 'return_to_base' : 'start'),
  button: () => 'press',
  input_button: () => 'press',
  scene: () => 'turn_on',
  script: () => 'turn_on',
  automation: () => 'toggle',
};

function domainOf(entityId) {
  return typeof entityId === 'string' && entityId.includes('.') ? entityId.split('.')[0] : '';
}

/**
 * Domains that report and cannot be commanded.
 *
 * USER-REPORTED, and the sentence is the whole rule: "you shouldnt click a
 * front door open/close that makes no sense it should just status report".
 * A contact sensor on the front door has no service behind it — there is
 * nothing in Home Assistant to call — so a tile that toggles on tap was
 * offering a control that could not exist. The generic `homeassistant.toggle`
 * fallback made this invisible rather than impossible: the call went out, the
 * door did not move, and the panel looked broken instead of read-only.
 *
 * The design rule this encodes: **a control implies a
 * service call; if there is no service, it is not a control.** So these get no
 * default tap and no default hold, and `reportOnly` lets a tile drop the
 * pressable affordance too — no pointer cursor, no role=button, no press
 * state. A door still *says* "Open" in red. It simply does not pretend you can
 * do anything about it from here.
 *
 * A dashboard may still configure an explicit action on one of these (a
 * binary_sensor whose tap navigates to the camera that watches it), because an
 * author asking for something specific is different from a default guessing.
 */
const REPORT_ONLY_DOMAINS = new Set(['binary_sensor', 'sensor']);

/** True when this entity's domain has no service to call. */
export function isReportOnly(entityId) {
  return REPORT_ONLY_DOMAINS.has(domainOf(entityId));
}

/**
 * The tap a tile performs when its dashboard did not name one.
 *
 * Everything commandable toggles, which is the behavior every actionable tile
 * has always had. Everything read-only does nothing at all.
 */
export function defaultTapAction(entityId) {
  return isReportOnly(entityId) ? { action: 'none' } : { action: 'toggle' };
}

/**
 * The hold a tile performs when its dashboard did not name one.
 *
 * Depth is the reward for holding, and a contact sensor has no depth to show:
 * "Front Door — Open, since 14:02" is the same sentence the face already says.
 * Opening an empty screen is the overlay version of a chip that lied, so it
 * does not open one.
 */
export function defaultHoldAction(entityId) {
  return isReportOnly(entityId) ? { action: 'none' } : { action: 'more-info' };
}

/**
 * Attach tap / hold / double-tap handling to an element.
 *
 * @param {HTMLElement} element
 * @param {object} handlers { onTap, onHold, onDoubleTap } — omit what is unused
 * @returns {() => void} detach
 */
export function attachGestures(element, { onTap, onHold, onDoubleTap } = {}) {
  const wantsDoubleTap = typeof onDoubleTap === 'function';
  let holdTimer = null;
  let tapTimer = null;
  let startX = 0;
  let startY = 0;
  let holdFired = false;
  let pending = false;
  let tracking = false;
  let moved = false;

  const clearHold = () => {
    if (holdTimer !== null) {
      clearTimeout(holdTimer);
      holdTimer = null;
    }
  };

  const onPointerDown = (event) => {
    if (event.button !== undefined && event.button !== 0) return;
    holdFired = false;
    tracking = true;
    moved = false;
    startX = event.clientX;
    startY = event.clientY;
    element.setPointerCapture?.(event.pointerId);

    if (typeof onHold === 'function') {
      holdTimer = setTimeout(() => {
        holdFired = true;
        holdTimer = null;
        // Haptic-ish confirmation that the hold registered.
        element.classList.add('is-held');
        onHold(event);
      }, HOLD_MS);
    }
  };

  const onPointerMove = (event) => {
    if (!tracking) return;
    // The *peak* excursion decides, not where the finger happens to end.
    // Checking only the release position let a drag that wandered 20px and
    // came home read as a tap — a dim that also toggled. Once the gesture has
    // crossed the boundary it is a drag for good.
    if (
      Math.abs(event.clientX - startX) >= MOVE_TOLERANCE_PX ||
      Math.abs(event.clientY - startY) >= MOVE_TOLERANCE_PX
    ) {
      moved = true;
      clearHold();
    }
  };

  const onPointerUp = (event) => {
    // A release whose press this element never saw is not this element's
    // gesture. Inner controls (roster rows) stop the pointerdown but let the
    // pointerup bubble — before this guard, their tap also fired the tile's.
    if (!tracking && !holdFired) return;
    clearHold();
    tracking = false;
    element.classList.remove('is-held');
    element.releasePointerCapture?.(event.pointerId);

    if (holdFired) return; // the hold already acted
    if (
      moved ||
      Math.abs(event.clientX - startX) >= MOVE_TOLERANCE_PX ||
      Math.abs(event.clientY - startY) >= MOVE_TOLERANCE_PX
    ) {
      return; // it was a drag/scroll
    }

    if (!wantsDoubleTap) {
      onTap?.(event); // fire immediately — no reason to wait
      return;
    }

    if (pending) {
      pending = false;
      clearTimeout(tapTimer);
      onDoubleTap(event);
    } else {
      pending = true;
      tapTimer = setTimeout(() => {
        pending = false;
        onTap?.(event);
      }, DOUBLE_TAP_WINDOW_MS);
    }
  };

  const onPointerCancel = () => {
    clearHold();
    tracking = false;
    element.classList.remove('is-held');
  };

  // The artifact's keyboard contract: "tiles have role=button tabindex=0;
  // Enter/Space trigger click". A div with role=button gets no synthetic click
  // from the browser, so without this every tile whose activator is not a
  // native <button> was focusable but inert to the keyboard.
  //
  // Native controls are left alone: a real <button> (roster rows, member
  // names) synthesizes its own click on Enter/Space, and those rows already
  // route the keyboard click through their own handlers — a second path here
  // would double-fire them.
  const onKeyDown = (event) => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    const target = event.target;
    if (!(target instanceof Element)) return;
    if (target.closest('button, a[href], input, select, textarea')) return;
    // Only the stamped activator answers — the element itself, or the inner
    // role=button base.js narrowed the accessible role to.
    if (target !== element && target.getAttribute('role') !== 'button') return;
    // Space must not scroll the board while it operates a tile.
    event.preventDefault();
    onTap?.(event);
  };

  element.addEventListener('pointerdown', onPointerDown);
  element.addEventListener('pointermove', onPointerMove);
  element.addEventListener('pointerup', onPointerUp);
  element.addEventListener('pointercancel', onPointerCancel);
  element.addEventListener('keydown', onKeyDown);

  return () => {
    clearHold();
    clearTimeout(tapTimer);
    element.removeEventListener('pointerdown', onPointerDown);
    element.removeEventListener('pointermove', onPointerMove);
    element.removeEventListener('pointerup', onPointerUp);
    element.removeEventListener('pointercancel', onPointerCancel);
    element.removeEventListener('keydown', onKeyDown);
  };
}

/**
 * Execute a configured action.
 *
 * @param {object} action the ActionConfig from dashboard JSON
 * @param {object} ctx widget render context
 * @param {string} [entityId] the widget's primary entity
 */
export async function runAction(action, ctx, entityId) {
  if (!action || action.action === 'none' || !action.action) return;

  // A PIN is collected here and verified on the server (FR-SEC-5); the
  // dialog only asks. `require_pin` implies a prompt whether or not `confirm`
  // is set — a lock marked "needs a PIN" that fired on a bare tap because
  // nobody also ticked "confirm" was the shape of security-2.
  let pin;
  if (action.confirm || action.require_pin) {
    const label = action.confirm_text
      || (action.require_pin ? 'Enter the PIN to continue' : 'Are you sure?');
    const answer = await ctx.confirm?.(label, { requirePin: Boolean(action.require_pin) });
    if (!answer) return;
    if (action.require_pin && typeof answer === 'string') pin = answer;
  }
  const guard = action.require_pin ? { pin, requirePin: true } : {};
  // A PIN the server refuses is told to the person and ends here. The tap's
  // caller (`wireActions`) does nothing with a rejection, and a lock is not
  // an optimistic domain, so without this a wrong PIN was a tap that simply
  // did nothing — the one control where silence reads as "it worked".
  const told = async (run) => {
    try {
      await run();
    } catch (error) {
      if (error?.code !== 'pin_required') throw error;
      ctx.notify?.(error.message || 'This action requires a PIN', 'error');
    }
  };

  const target = action.entity_id || entityId;

  switch (action.action) {
    case 'toggle':
      await told(() => toggleEntity(ctx, target, guard));
      break;

    case 'more-info':
      // The card's config travels with the request, so the screen can wear the
      // name the card wears. Without it, holding the desk's weather card —
      // titled "Office" on the board — opened a screen headed "Forecast Home":
      // two names for one thing, the second being the entity id's opinion
      // rather than the board's. Optional, because the strip and the alert
      // rows open more-info with no card behind them.
      ctx.openMoreInfo?.(target, { config: ctx.config });
      break;

    case 'call-service': {
      if (!action.service || !action.service.includes('.')) return;
      const [domain, service] = action.service.split('.', 2);
      await told(() =>
        ctx.callService(domain, service, {
          target: Object.keys(action.target ?? {}).length
            ? action.target
            : target
              ? { entity_id: target }
              : {},
          serviceData: action.service_data ?? {},
          ...guard,
        }),
      );
      break;
    }

    case 'navigate':
      if (action.navigation_path) ctx.navigate?.(action.navigation_path);
      break;

    case 'dimmer':
      // Opened by the widget, which is the only thing that knows the entity's
      // supported color modes and its current level.
      ctx.openDimmer?.();
      break;

    case 'media-detail':
      // Opened by the widget, which is the only thing that knows which other
      // speakers the panel can see.
      ctx.openMediaDetail?.();
      break;

    case 'group-sheet':
      // Opened by the widget that owns the group, because only it knows which
      // entities are in it and how to operate them.
      ctx.openGroupSheet?.();
      break;

    case 'control-sheet':
      // A widget whose finer controls live in the sheet (fan speed, a number
      // entity's slider): the board face stays the compact tile, and the
      // widget — the only thing that knows its services — builds the depth.
      ctx.openControlsSheet?.();
      break;

    case 'timer-face':
      // A timer's tap is a verb, not a toggle, and which verb depends on what
      // it is doing: running pauses, paused resumes, idle opens the durations.
      // The default `toggle` would have called `homeassistant.toggle` at it,
      // which restarts from the beginning — the one outcome nobody wants from
      // a glance at a kitchen timer with four minutes left.
      ctx.onTimerTap?.();
      break;

    case 'list-sheet':
      // The compact list tile's depth (todo/shopping): the list itself lives
      // in the sheet, opened by the widget that knows which list and how to
      // write to it. The board face shows only the count.
      ctx.openListSheet?.();
      break;

    case 'group-toggle':
      // The artifact's Level 0: tapping a group tile toggles all its members.
      // Run by the widget, which is the only thing that knows the member list,
      // the domain's open/close semantics and each cover's travel limit.
      ctx.toggleGroup?.();
      break;

    case 'url': {
      // FR-SEC-6: a `javascript:` URL in a dashboard must not execute.
      const url = safeUrl(action.url);
      if (url) window.open(url, '_blank', 'noopener,noreferrer');
      break;
    }

    default:
      break;
  }
}

/**
 * Domains whose toggle latches a plain on/off that the tile face wears as
 * `is-on` — exactly the entries above whose service is literally `toggle`.
 *
 * The others are excluded on purpose: a cover *travels* (flipping it "open"
 * while it reads "opening" is a lie twice over), a lock's states are worth
 * never guessing at, a vacuum's tap is a verb, and a button/scene/script has
 * no latched state to flip.
 */
const OPTIMISTIC_DOMAINS = new Set([
  'light', 'switch', 'input_boolean', 'fan', 'siren', 'humidifier', 'automation',
]);

/**
 * Optimistic update — FR-HA-4.
 *
 * Flips the UI immediately, then reconciles: if the service call fails, the
 * flip is reverted, an error surfaced, and the widget re-rendered from
 * authoritative state. Without the revert, a failed call leaves a light
 * showing "on" that is actually off, which is worse than no optimism at all.
 *
 * Never rethrows: the flip itself is the acknowledgment a tap needs, and the
 * failure path is fully handled here — a caller that must observe failure
 * (the roster's row-level optimism) takes the plain path instead.
 */
export async function optimistic(root, ctx, { apply, revert }, call) {
  apply();
  root.classList.add('is-optimistic');
  try {
    await call();
  } catch (error) {
    // The explicit revert, not only a re-render request: the runtime supplies
    // `requestUpdate`, but the overlay contexts do not, and a guess that
    // outlives its refusal is the one outcome this helper exists to prevent.
    root.classList.remove('is-optimistic');
    revert();
    root.classList.add('is-error');
    setTimeout(() => root.classList.remove('is-error'), 1500);
    // A profile's refusal is calm, not an error (core/access.js).
    ctx.notify?.(error?.message ?? 'Action failed', error?.code === 'not_permitted' ? 'info' : 'error');
    // Re-render from authoritative state, discarding the optimistic guess.
    ctx.requestUpdate?.();
    return false;
  }
  // The real state change arriving over the socket clears this.
  setTimeout(() => root.classList.remove('is-optimistic'), 2000);
  return true;
}

/** The `toggle` action, resolved per domain. `guard` carries a collected
 * `pin` (and `requirePin`) through to the call — a guarded lock's tap is a
 * toggle, and the PIN has to reach the frame the toggle sends. */
export async function toggleEntity(ctx, entityId, guard = {}) {
  if (!entityId) return;
  const domain = domainOf(entityId);
  const state = ctx.states?.[entityId] ?? ctx.state;

  const call = () => {
    const resolver = TOGGLE_SERVICE[domain];
    if (resolver) {
      return ctx.callService(domain, resolver(state), {
        target: { entity_id: entityId }, ...guard,
      });
    }
    // homeassistant.toggle works for anything with on/off semantics, which is
    // what keeps new domains working without a code change (FR-W-3's spirit).
    return ctx.callService('homeassistant', 'toggle', {
      target: { entity_id: entityId }, ...guard,
    });
  };

  /* The tap flips the tile *before* the house answers — FR-HA-4.
   *
   * The full round trip is tap → backend → HA → state push → 50ms flush →
   * paint, and a tile that sits inert through all of it reads as a missed
   * press, which earns a second tap and a light that blinks. The flip here is
   * the acknowledgment; the state push remains the source of truth when it
   * arrives, and a refused call reverts.
   *
   * Only the tile's *own* entity, on its own element. The group roster routes
   * through here too, with the group card's ctx and a member's id — its rows
   * are already optimistic at the row (entity-group.js), and flipping `is-on`
   * on the card for a member's tap is the right value on the wrong subject.
   * That path also relies on the rejection propagating, which the plain call
   * below preserves.
   *
   * The identity check cannot see through a *rebound* ctx: a caller that
   * spreads its ctx and swaps `config` for a member entity makes that member
   * read as the tile's own, and the flip lands on a card whose update may
   * never reconcile it. Such a caller must drop `element` from the rebound
   * ctx too — the floorplan's pins do exactly this (picture-elements.js). */
  const ownEntity = ctx.config?.entity_id ?? ctx.config?.entity;
  if (ctx.element && entityId === ownEntity && OPTIMISTIC_DOMAINS.has(domain)) {
    const tile = ctx.element;
    const wasOn = tile.classList.contains('is-on');
    await optimistic(tile, ctx, {
      apply: () => tile.classList.toggle('is-on', !wasOn),
      revert: () => tile.classList.toggle('is-on', wasOn),
    }, call);
    return;
  }
  await call();
}

/**
 * Wrap a `callService` so a server-side `pin_required` becomes one prompt
 * and one retry (FR-SEC-5, security-2).
 *
 * The server decides from the published board which entities are guarded,
 * so a call can be refused with `pin_required` even when nothing on this
 * side asked — a widget that drives the socket directly rather than through
 * `runAction`, or a board republished with a new guard under a page that has
 * not reloaded. Rather than every such caller learning about PINs, the one
 * wrapper the runtime hands out asks once and retries once. A second refusal
 * (wrong PIN) or a canceled prompt rejects with the original error, so the
 * widget's optimistic update reverts exactly as for any other refusal; a call
 * that already carried a PIN is never re-prompted, which is what keeps this
 * from looping.
 *
 * @param {(domain: string, service: string, options?: object) => Promise} callService
 * @param {{prompt?: (message: string, options: {requirePin: boolean}) => Promise}} [deps]
 */
export function withPinRetry(callService, { prompt = confirmDialog } = {}) {
  return async (domain, service, options = {}) => {
    try {
      return await callService(domain, service, options);
    } catch (error) {
      if (error?.code !== 'pin_required' || options.pin != null) throw error;
      const pin = await prompt('This action requires a PIN', { requirePin: true });
      if (!pin) throw error;
      return callService(domain, service, { ...options, pin, requirePin: true });
    }
  };
}

/**
 * A confirmation dialog for risky actions (FR-W-5, FR-SEC-5).
 * Returns a promise resolving true/false. The PIN variant is verified
 * server-side; this only collects it.
 */
export function confirmDialog(message, { requirePin = false } = {}) {
  return new Promise((resolve) => {
    const pinInput = requirePin
      ? el('input', {
          class: 'hd-confirm__pin',
          attrs: { type: 'password', inputmode: 'numeric', autocomplete: 'off',
            'aria-label': 'PIN' },
        })
      : null;

    const finish = (value) => {
      overlay.remove();
      document.removeEventListener('keydown', onKeyDown);
      resolve(value === true ? (requirePin ? pinInput.value : true) : false);
    };

    const onKeyDown = (event) => {
      if (event.key === 'Escape') finish(false);
      if (event.key === 'Enter') finish(true);
    };

    const dialog = el('div', {
      class: 'hd-confirm',
      attrs: { role: 'alertdialog', 'aria-modal': 'true' },
      children: [
        el('p', { class: 'hd-confirm__message', text: message }),
        pinInput,
        el('div', {
          class: 'hd-confirm__buttons',
          children: [
            el('button', {
              class: ['hd-btn', 'hd-btn--ghost'],
              text: 'Cancel',
              attrs: { type: 'button' },
              on: { click: () => finish(false) },
            }),
            el('button', {
              class: ['hd-btn', 'hd-btn--primary'],
              text: 'Confirm',
              attrs: { type: 'button' },
              on: { click: () => finish(true) },
            }),
          ],
        }),
      ],
    });

    const overlay = el('div', {
      class: 'hd-overlay',
      children: [dialog],
      on: {
        click: (event) => {
          // Tapping the backdrop cancels — FR-R-5's "never trap the panel"
          // applies to our own dialogs too.
          if (event.target === overlay) finish(false);
        },
      },
    });

    document.addEventListener('keydown', onKeyDown);
    document.body.appendChild(overlay);
    (pinInput ?? dialog.querySelector('.hd-btn--primary'))?.focus();
  });
}

export { replaceChildren };
