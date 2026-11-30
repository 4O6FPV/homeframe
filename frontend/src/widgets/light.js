/**
 * Light widget — FR-W-2 (Tier 1).
 *
 * "Light | light (63) | toggle · **drag-to-dim** · color/temp"
 * "drag-to-dim sets brightness with debounce (no service spam — ≤1 call/150ms)"
 *
 * Drag-to-dim is the interaction the existing proof-of-concept already got
 * right (§2), so the behaviour is preserved deliberately: the whole tile is the
 * dim surface, dragging paints locally at frame rate while the service call is
 * rate-limited, and releasing always sends the final value.
 *
 * The tile also has to distinguish a *tap* (toggle) from a *drag* (dim) on the
 * same surface, which is why dragging past a threshold suppresses the tap.
 */

import { el } from '../core/dom.js';
import { DRAG_THRESHOLD_PX } from '../core/dragcontrol.js';
import { brightnessData } from '../core/effects.js';
import {
  brightnessToPercent,
  friendlyName,
  isUnavailable,
  isolate,
  percentToBrightness,
} from '../core/format.js';
import { dimTarget } from '../core/levels.js';
import { rateLimited } from '../core/rate.js';
import { tweenNumber } from '../core/tween.js';
import { openLightDetail } from '../detail/light.js';
import { createTile, updateTile } from './base.js';

export default {
  type: 'light',
  displayName: 'Light',
  category: 'entity',
  defaultSize: { w: 4, h: 3 },
  minSize: { w: 2, h: 2 },
  supportedDomains: ['light'],

  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Light', required: true, domains: ['light'] },
    { key: 'name', type: 'text', label: 'Name override' },
    { key: 'icon', type: 'icon', label: 'Icon' },
    { key: 'drag_to_dim', type: 'boolean', label: 'Drag to dim', default: true },
    { key: 'show_percentage', type: 'boolean', label: 'Show brightness %', default: true },
  ],

  render(ctx) {
    const entityId = ctx.config?.entity_id ?? '';
    const dimFill = el('div', { class: 'hd-light__fill' });

    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--light',
      body: el('div', { class: 'hd-light__body', children: [dimFill] }),
    });

    // Tap toggles, drag dims, hold opens a proper dimmer.
    //
    // Drag-on-the-tile works but is invisible — nothing on a tile says "you
    // can slide this", so most people never find it. The hold sheet is the
    // discoverable path to the same control, with room for colour temperature
    // as well, which will not fit on a tile at all.
    // The full detail screen, not the old dimmer sheet: brightness as a ring,
    // and — where the bulb says it can — colour, temperature and its own effect
    // list. The sheet stayed for two releases because it was adequate; a sheet
    // caps its height at half the panel, which is precisely where a colour
    // wheel will not fit.
    root._openDimmer = () => openLightDetail(entityId, root._ctx ?? ctx, { origin: root });

    const state = {
      dragging: false,
      startY: 0,
      startX: 0,
      startPercent: 0,
      localPercent: null,
      suppressTap: false,
    };

    const sendBrightness = rateLimited((percent) => {
      const live = root._ctx ?? ctx;
      // Whatever callService returns (or throws) is taken as a promise: the
      // rate limiter fires 150 ms later, when the context may be one whose
      // call returns nothing, and `.catch` of undefined was an unhandled error.
      let sent;
      try {
        sent = live.callService('light', 'turn_on', {
          // A light group dims its lit members only, never lighting the rest.
          target: { entity_id: dimTarget(entityId, live.states) },
          // Dimming keeps a running effect running (core/effects.js) — some
          // lamps answer a bare brightness by going plain white.
          serviceData: brightnessData(live.state, percentToBrightness(percent)),
        });
      } catch (error) {
        sent = Promise.reject(error);
      }
      Promise.resolve(sent).catch((error) => live.notify?.(error?.message ?? 'Could not set brightness', 'error'));
    }, 150);

    /* The brightness lives in the state line — "On · 70%", hue ink — exactly
     * where the artifact's lights tile says it (`2 of 4 on · 70%`). The old
     * face set it as a 40px poster in the tile's corner, which made the least
     * important number on the board its loudest voice. The fill still shows
     * the level as a wash; the line says it in words. */
    const paint = (percent, { animate = false } = {}) => {
      dimFill.style.height = `${Math.max(0, Math.min(100, percent))}%`;
      dimFill.style.setProperty('--hd-level', `${Math.max(0, Math.min(100, percent))}%`);
      const live = root._ctx ?? ctx;
      if (isUnavailable(live.state)) {
        refs.valueNode.textContent = 'Unavailable';
        return;
      }
      if (live.state?.state !== 'on') {
        refs.valueNode.textContent = 'Off';
        return;
      }
      const withPercent = live.config?.show_percentage !== false
        && live.state?.attributes?.brightness !== undefined;
      if (!withPercent) {
        refs.valueNode.textContent = 'On';
        return;
      }
      // Under a finger the number tracks the fill exactly; a tween here would
      // lag the drag it is supposed to be reporting.
      if (animate) {
        tweenNumber(refs.valueNode, percent, {
          format: (value) => `On · ${Math.round(value)}%`,
        });
      } else {
        refs.valueNode.textContent = `On · ${Math.round(percent)}%`;
      }
    };

    /* Whether this face owns the vertical drag.
     *
     * On a wall the default is on, as it always was — `drag_to_dim: false`
     * turns it off. On a held board the default flips to *off* (RUNTIME-FIX
     * #2): a phone page's vertical axis belongs to scroll, and a full-width
     * tile that dims on a downward swipe is the office scroll-trap one level
     * down. Dimming still lives behind hold (the detail dial). An author can
     * opt back in with `drag_to_dim: true`, and where they do the tile takes
     * `touch-action: pan-x` (runtime.css, held-scoped) so the JS dim and the
     * browser's pan never race. `has-drag` is the single source of truth for
     * both that CSS and the drag hint (RUNTIME-FIX #9): the hint must never
     * advertise a gesture the tile does not have. */
    const opted = ctx.config?.drag_to_dim;
    const dragToDim = opted === undefined || opted === null ? !ctx.held : opted !== false;
    if (dragToDim) {
      root.classList.add('has-drag');
      root.addEventListener('pointerdown', (event) => {
        // Live context: the render-time one has null state (see base.js).
        const live = root._ctx ?? ctx;
        if (isUnavailable(live.state)) return;
        state.dragging = true;
        state.suppressTap = false;
        state.startY = event.clientY;
        state.startX = event.clientX;
        state.startPercent = brightnessToPercent(live.state?.attributes?.brightness ?? 0);
      });

      root.addEventListener('pointermove', (event) => {
        if (!state.dragging) return;
        const deltaY = state.startY - event.clientY;
        if (Math.abs(deltaY) < DRAG_THRESHOLD_PX &&
            Math.abs(event.clientX - state.startX) < DRAG_THRESHOLD_PX) {
          return;
        }
        // Past the threshold this is a dim; the tap handler must not also fire.
        state.suppressTap = true;
        root.setPointerCapture?.(event.pointerId);

        const height = root.getBoundingClientRect().height || 1;
        const next = Math.max(1, Math.min(100, state.startPercent + (deltaY / height) * 100));
        state.localPercent = next;
        paint(next);
        sendBrightness(next);
      });

      const endDrag = () => {
        if (!state.dragging) return;
        state.dragging = false;
        if (state.suppressTap) {
          // Release sends immediately so the light settles where the finger
          // left it rather than at the last throttled sample.
          sendBrightness.flush();
          // Hold the local value briefly; the real state arrives over the
          // socket and takes over.
          setTimeout(() => {
            state.localPercent = null;
          }, 1200);
        }
      };
      root.addEventListener('pointerup', endDrag);
      root.addEventListener('pointercancel', () => {
        state.dragging = false;
        sendBrightness.cancel();
        state.localPercent = null;
      });

      // Suppress the tile's toggle when the gesture was a dim.
      root.addEventListener(
        'click',
        (event) => {
          if (state.suppressTap) {
            event.stopPropagation();
            event.preventDefault();
            state.suppressTap = false;
          }
        },
        true,
      );
    }

    // The value line is composed here (`On · 70%`, tweened during a remote
    // change); `updateTile` must not overwrite it with bare `formatState`.
    root._refs = { ...refs, dimFill, state, paint, entityId, ownsValue: true };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;

    // Hold is more-info by default across every widget; on a dimmable light the
    // dimmer is what you actually reached for, and more-info stays on
    // double-tap.
    //
    // Applied here rather than once at render, because `updateTile` reassigns
    // `element._ctx` and the gesture layer reads the hold action off that. For
    // a light the activator *is* the root, so a default set at render time was
    // overwritten by the very first update — which `render` performs itself,
    // before the tile has even been inserted. Hold has therefore been opening
    // more-info on every light since the sheet was written.
    const enriched = {
      ...ctx,
      openDimmer: root._openDimmer,
      // Only a hold the author actually *set* wins. A widget arrives from the
      // server with `hold: null` — the model fills the shape in — and a truthy
      // check on `ctx.actions?.hold` is what makes that null fall through to
      // the default instead of silently replacing it.
      actions: ctx.actions?.hold
        ? ctx.actions
        : { ...ctx.actions, hold: { action: 'dimmer' } },
    };
    updateTile(root, refs, enriched);
    if (refs.activator && refs.activator !== root) refs.activator._ctx = enriched;

    const on = enriched.state?.state === 'on';
    const brightness = enriched.state?.attributes?.brightness;
    // A light that is on with no brightness attribute is a non-dimmable
    // switch-alike; showing 0% would be wrong, so it reads as full.
    const actual = on ? (brightness === undefined ? 100 : brightnessToPercent(brightness)) : 0;

    // Never fight an in-progress drag with an incoming state update.
    const shown = refs.state.dragging || refs.state.localPercent !== null
      ? refs.state.localPercent ?? actual
      : actual;

    // Animated only when the change came from elsewhere — somebody else's
    // phone, an automation, a schedule. Those are the ones worth noticing.
    refs.paint(shown, { animate: !refs.state.dragging && refs.state.localPercent === null });
    root.classList.toggle('is-on', on);
    root.setAttribute(
      'aria-label',
      `${isolate(friendlyName(ctx.state, ctx.config, refs.entityId))}${on ? `, ${Math.round(actual)}%` : ', off'}`,
    );
  },

  // No widget hook for the tap: `onAction` was dead code — see toggleWidget's
  // note. The optimistic flip lives in `toggleEntity` (core/actions.js), on
  // the path a tap actually travels.
};
