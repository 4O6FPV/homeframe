/**
 * Drag on the card to set its level; tap to toggle.
 *
 * The gesture the whole card design depends on. Once a card can be dragged, it
 * does not need a slider drawn on it and it does not need a row of buttons —
 * which is what lets the card be an icon, a name, a state and a thin meter,
 * instead of a control panel with a name on it.
 *
 * The hard part is that tap and drag share one surface, and getting the
 * boundary wrong is the difference between a control and a hazard: dim a light
 * and have it also toggle off, or tap it and have it jump to 12% because your
 * thumb moved two pixels. So:
 *
 *   - Nothing happens until the finger has traveled past a threshold. Below
 *     that it is a tap, and the level is never touched.
 *   - Once it *is* a drag, the tap is suppressed for that gesture.
 *   - The value under the finger is local, and stays local for a moment after
 *     release — the real state arrives over the socket a beat later, and
 *     letting it win immediately makes the card snap back to where it was.
 *
 * Extracted from the light tile, which had all of this and was the only thing
 * that did. A group card needs exactly the same behavior, and a second copy of
 * a gesture this fiddly is a second set of these bugs.
 */

import { isRtl } from './i18n.js';
import { rateLimited, SETTLE_MS } from './rate.js';

/**
 * How far a finger must travel before it is a drag rather than a tap.
 *
 * One constant, one boundary: `attachGestures` (core/actions.js) imports this
 * as its own tap slop, so the two layers that share a surface agree about
 * every gesture — below the threshold it is a tap and the level is never
 * touched; at or past it, it is a drag and the tap never fires. When the
 * gesture layer tolerated 10px while this engaged at 8, a 9px move committed
 * a brightness AND toggled the light — the exact hazard named above.
 */
export const DRAG_THRESHOLD_PX = 8;

/**
 * **Why some controls do not send while you drag them.**
 *
 * A dimmer follows your finger: every intermediate value is a real brightness,
 * arrives instantly, and the light tracking your thumb is the whole point.
 *
 * A blind is a motor. Every `set_cover_position` *interrupts* the travel in
 * progress and starts a new one, and the call does not come back until the
 * integration is satisfied — seconds, not milliseconds. So a two-second drag
 * at one command per 150ms queues a dozen commands that each cancel the last,
 * against a request timeout of ten. What the kitchen actually saw was a flood
 * of timeouts and a blind that eventually moved: the last command won, and
 * every one before it was noise that delayed it.
 *
 * So mechanical things commit on release only. The preview still follows the
 * finger — the card shows where it will end up — and exactly one command is
 * sent, for the position the finger left. This is also what Apple Home and
 * Google Home do with blinds, for the same reason.
 */

const SEND_INTERVAL_MS = 250;
// How long the dragged value outlives the finger: `SETTLE_MS` from rate.js,
// shared with the slider so every control settles on the same clock.

/**
 * @param {HTMLElement} element the card
 * @param {object} options
 * @param {() => number} options.read current level, 0-100
 * @param {(percent: number) => void} options.onPreview paint, every frame
 * @param {(percent: number) => void} options.onCommit send, rate limited
 * @param {() => boolean} [options.enabled] false to ignore the gesture entirely
 * @param {'vertical'|'horizontal'} [options.axis]
 * @param {boolean} [options.stream] send while dragging, or only on release
 */
export function attachDragLevel(element, {
  read,
  onPreview,
  onCommit,
  enabled = () => true,
  axis = 'vertical',
  stream = true,
} = {}) {
  const state = {
    dragging: false,
    startX: 0,
    startY: 0,
    startPercent: 0,
    suppressTap: false,
    local: null,
  };

  const send = rateLimited((percent) => onCommit(percent), SEND_INTERVAL_MS);

  element.addEventListener('pointerdown', (event) => {
    if (!enabled()) return;
    state.dragging = true;
    state.suppressTap = false;
    state.startX = event.clientX;
    state.startY = event.clientY;
    state.startPercent = read();
  });

  element.addEventListener('pointermove', (event) => {
    if (!state.dragging) return;
    const deltaY = state.startY - event.clientY;
    // Toward the reading end is up: right to left, a drag to the left raises it.
    const deltaX = (event.clientX - state.startX) * (isRtl() ? -1 : 1);
    if (Math.abs(deltaY) < DRAG_THRESHOLD_PX && Math.abs(deltaX) < DRAG_THRESHOLD_PX) return;

    state.suppressTap = true;
    element.setPointerCapture?.(event.pointerId);
    // The bar grows under the finger.
    //
    // A 10px meter is right for reading a card from across the room and wrong
    // for setting one from 40cm — at that size your own fingertip covers the
    // thing you are aiming at. So the moment a drag begins the card says so:
    // the meter expands, the value comes up large, and both go back when you
    // let go. It also makes the gesture *discoverable*, which was the standing
    // complaint about drag-to-dim — nothing on a card said you could.
    element.classList.add('is-adjusting');

    const box = element.getBoundingClientRect();
    const travelled = axis === 'horizontal' ? deltaX : deltaY;
    const span = (axis === 'horizontal' ? box.width : box.height) || 1;
    const next = Math.max(0, Math.min(100, state.startPercent + (travelled / span) * 100));
    state.local = next;
    onPreview(next);
    // Streaming is right for a dimmer and wrong for a motor. See `stream`.
    if (stream) send(next);
  });

  const end = () => {
    if (!state.dragging) return;
    state.dragging = false;
    element.classList.remove('is-adjusting');
    if (!state.suppressTap) return;
    if (stream) {
      // Release sends immediately, so the thing settles where the finger left
      // it rather than at the last throttled sample.
      send.flush();
    } else if (state.local !== null) {
      // Nothing was queued during the drag, and `flush` only emits a *pending*
      // call — so flushing here would send nothing at all and the blind would
      // never move. This is the one command the whole gesture exists to send.
      onCommit(state.local);
    }
    setTimeout(() => {
      state.local = null;
    }, SETTLE_MS);
  };
  element.addEventListener('pointerup', end);
  element.addEventListener('pointercancel', () => {
    state.dragging = false;
    element.classList.remove('is-adjusting');
    send.cancel();
    state.local = null;
  });

  // Capture phase, so it runs before the tile's own click handler: by the
  // bubble phase the toggle has already happened.
  element.addEventListener(
    'click',
    (event) => {
      if (!state.suppressTap) return;
      event.stopPropagation();
      event.preventDefault();
      state.suppressTap = false;
    },
    true,
  );

  return {
    /** The value under the finger, or null when state should win. */
    get local() {
      return state.local;
    },
    get dragging() {
      return state.dragging;
    },
  };
}
