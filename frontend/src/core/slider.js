/**
 * Drag control shared by light brightness, cover position, volume, and
 * setpoints — FR-W-2, NFR-9.
 *
 * Built on pointer events rather than `<input type=range>` because the panels
 * are touch-first and the native thumb is a ~20px target against NFR-9's
 * 44-64px minimum. The whole bar is the target here.
 *
 * `onInput` fires continuously (for the local optimistic paint) and `onCommit`
 * is rate-limited (for the service call), so the UI tracks the finger at 60fps
 * while HA sees ≤1 call/150ms.
 */

import { el } from './dom.js';
import { inlineStep, isRtl } from './i18n.js';
import { clamp } from './format.js';
import { rateLimited, DEFAULT_INTERVAL_MS, SETTLE_MS } from './rate.js';

/**
 * @param {object} options
 * @param {number} options.value
 * @param {number} [options.min]
 * @param {number} [options.max]
 * @param {number} [options.step]
 * @param {'horizontal'|'vertical'} [options.orientation]
 * @param {(value: number) => void} [options.onInput] every movement
 * @param {(value: number) => void} [options.onCommit] rate-limited + on release
 * @param {string} [options.label] accessible label
 * @param {boolean} [options.disabled]
 */
export function createSlider({
  value = 0,
  min = 0,
  max = 100,
  step = 1,
  orientation = 'horizontal',
  onInput,
  onCommit,
  label = 'Value',
  disabled = false,
  intervalMs = DEFAULT_INTERVAL_MS,
  // Send while dragging, or only when the interaction ends. False for a motor:
  // see `core/dragcontrol.js` for why a blind must not be streamed positions.
  stream = true,
} = {}) {
  const fill = el('div', { class: 'hd-slider__fill' });
  const root = el('div', {
    class: ['hd-slider', `hd-slider--${orientation}`, disabled ? 'is-disabled' : null],
    attrs: {
      role: 'slider',
      tabindex: disabled ? '-1' : '0',
      'aria-label': label,
      'aria-valuemin': String(min),
      'aria-valuemax': String(max),
      'aria-valuenow': String(value),
      'aria-disabled': disabled ? 'true' : 'false',
    },
    children: [fill],
  });

  let current = clamp(Number.isFinite(Number(value)) ? Number(value) : min, min, max);
  let dragging = false;
  /* Until when the released value is the slider's own.
   *
   * Every slider in the house snapped back on the batch after a release: the
   * commit is on the wire, the house has not answered, and the next state
   * batch still says the OLD level — which `setValue` faithfully painted,
   * until the echo arrived a second later and the pill jumped forward again
   * (measured on the dock's volume, the player screen's room rows, the music
   * face). So a committed value holds against the house for `SETTLE_MS`, the
   * same clock the card drag settles on. Only a real commit starts it — the
   * release, or a keyboard step — never the rate-limited mid-drag sends of a
   * streaming slider, which are the finger's and not a landing. */
  let heldUntil = 0;
  /* What the drag itself sent, and until when those levels are stale.
   *
   * A streaming slider's mid-drag sends come back as echoes in order, a beat
   * behind the finger, so after a release the house is still answering the
   * drag. The matching echo ends `heldUntil` (see `setValue`) — and once it
   * has, the echo of a mid-drag send would paint: drag to 80, overshoot to 60,
   * lift back at 80, and the send cadence that caught 80 on the way past has
   * the house answer 80, 60, 80. The first ends the hold, the 60 paints, the
   * pill bounces — exactly what the window exists to hide. So the levels the
   * drag sent stay stale for the whole window even after the echo, and only
   * they do: a house pushing back to a level the finger never sent is still
   * followed the moment the echo lands. Recorded at the send, not the paint,
   * so the set is what the house will echo and nothing more; the release
   * itself is never in it, `end` has cleared `dragging` before it sends. */
  const streamed = new Set();
  let settleUntil = 0;

  const commit = rateLimited((next) => {
    if (dragging) streamed.add(next);
    onCommit?.(next);
  }, intervalMs);

  /* What the track shows, so an unchanged value is not written again.
   *
   * The dock's volume and the music face's group track are set from every
   * state batch, and under the saver that was a style write and an aria
   * write into a canvas nobody can see — a resting kitchen on its Media tab
   * committing a frame a second for a pill that had not moved. Same value,
   * no write: the compositor only has work when the picture changes. */
  let painted = null;
  const paint = (next) => {
    if (next === painted) return;
    painted = next;
    const percent = ((next - min) / (max - min)) * 100;
    if (orientation === 'vertical') fill.style.height = `${percent}%`;
    else fill.style.width = `${percent}%`;
    // Above zero the pill is at least a full circle (widgets/slider.css): at
    // zero, nothing.
    fill.classList.toggle('is-zero', percent <= 0);
    root.setAttribute('aria-valuenow', String(next));
  };

  const valueFromEvent = (event) => {
    const rect = root.getBoundingClientRect();
    const ratio =
      orientation === 'vertical'
        ? 1 - (event.clientY - rect.top) / rect.height
        // Right to left the track fills from its right end (widgets/slider.css).
        : isRtl() ? (rect.right - event.clientX) / rect.width : (event.clientX - rect.left) / rect.width;
    const raw = min + clamp(ratio, 0, 1) * (max - min);
    return clamp(Math.round(raw / step) * step, min, max);
  };

  const apply = (next, { commitNow = false } = {}) => {
    if (next === current && !commitNow) return;
    current = next;
    paint(next);
    onInput?.(next);
    // Always queue, then flush when the interaction has ended. `flush()` only
    // emits a *pending* trailing call, so flushing without queuing first is a
    // no-op — which is what made every arrow key move the handle on screen and
    // send nothing to Home Assistant. Keyboard control of a slider was
    // decorative, and only a keyboard user would ever have noticed.
    // A non-streaming control still queues, so `flush` has something to send
    // when the finger lifts — it just does not emit mid-drag.
    if (stream || !dragging || commitNow) commit(next);
    if (commitNow || (!stream && !dragging)) commit.flush();
    if (commitNow) {
      heldUntil = Date.now() + SETTLE_MS;
      settleUntil = heldUntil;
    }
  };

  root.addEventListener('pointerdown', (event) => {
    if (disabled) return;
    dragging = true;
    // A new gesture: what the last one sent has been answered or is about to
    // be, and this one records its own.
    streamed.clear();
    root.setPointerCapture?.(event.pointerId);
    root.classList.add('is-dragging');
    // Act on the initial press too: tapping a point on the bar should jump
    // there, not require a drag.
    apply(valueFromEvent(event));
    event.preventDefault();
  });

  root.addEventListener('pointermove', (event) => {
    if (!dragging || disabled) return;
    apply(valueFromEvent(event));
  });

  const end = (event) => {
    if (!dragging) return;
    dragging = false;
    root.releasePointerCapture?.(event.pointerId);
    root.classList.remove('is-dragging');
    // Release always sends, so the final resting value is never left in a
    // pending timer.
    apply(valueFromEvent(event), { commitNow: true });
  };
  root.addEventListener('pointerup', end);
  root.addEventListener('pointercancel', () => {
    dragging = false;
    root.classList.remove('is-dragging');
    commit.cancel();
    // Nothing was sent, so there is nothing to hold for: the house's next
    // word is the right one.
    heldUntil = 0;
    settleUntil = 0;
  });

  root.addEventListener('keydown', (event) => {
    if (disabled) return;
    const large = (max - min) / 10;
    const moves = {
      ArrowUp: step, ArrowDown: -step,
      PageUp: large, PageDown: -large,
      Home: min - current, End: max - current,
    };
    // Left and right follow the track, which is mirrored right to left (WAI-ARIA
    // slider); a vertical track has no reading direction: Right raises it.
    const along = orientation === 'vertical'
      ? ({ ArrowRight: 1, ArrowLeft: -1 }[event.key] ?? 0)
      : inlineStep(event.key);
    const delta = along ? along * step : moves[event.key];
    if (delta === undefined) return;
    event.preventDefault();
    // A step is a commit with no drag behind it, so nothing an earlier drag
    // sent should stay stale on its window.
    streamed.clear();
    apply(clamp(current + delta, min, max), { commitNow: true });
  });

  paint(current);

  return {
    root,
    /** Update from authoritative state without firing a service call. */
    setValue(next) {
      if (dragging) return; // never fight the user's finger
      // Home Assistant attributes are routinely null or missing — a light that
      // is off has no usable `brightness` — and a bad value here paints a NaN
      // width and announces "NaN" to a screen reader. Keep the last good value
      // instead: stale is better than nonsense.
      //
      // Null is checked separately because `Number(null)` is 0, not NaN: a
      // finite check alone lets it through and silently sets the slider to
      // zero, which on a dimmer is a room going dark on a state update.
      if (next === null || next === undefined || next === '') return;
      const value = Number(next);
      if (!Number.isFinite(value)) return;
      const clamped = clamp(value, min, max);
      // A stale batch inside the settle window is the old level on its way
      // out; the echo that matches the release passes through harmlessly.
      if ((dragging || Date.now() < heldUntil) && clamped !== current) return;
      // So is the echo of a level the drag itself sent, for the whole window:
      // the matching echo below may already have ended the hold, but the
      // house answers the drag in order and may still be behind it.
      if (clamped !== current && streamed.has(clamped) && Date.now() < settleUntil) return;
      // And ends the hold. The echo is the house answering, so the window
      // has done its job; a house that then pushes back — a volume it
      // refused, a light clamping to its own range — is followed at once,
      // not after the rest of the window and then only on the batch after
      // it, which for a light with no periodic batches could be never.
      if (clamped === current) {
        heldUntil = 0;
        return;
      }
      current = clamped;
      paint(current);
    },
    isDragging: () => dragging,
    destroy: () => commit.cancel(),
  };
}
