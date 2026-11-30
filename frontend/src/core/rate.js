/**
 * Rate limiting for continuous controls — FR-W-2.
 *
 * "drag-to-dim sets brightness with debounce (no service spam)": at most one
 * command per 250 ms (UI-STANDARDS TCH-10; it was 150 ms until 2026-11-27).
 *
 * A brightness drag fires a pointermove every frame: at 60fps that is 60
 * service calls a second per slider, which floods HA and makes the light
 * stutter as it tries to follow. But a plain debounce (wait for silence, then
 * send) makes the light do nothing until you let go, which feels broken.
 *
 * So this is leading + trailing: send immediately, then at most one call per
 * interval while the drag continues, and always send a final call with the
 * value the user actually landed on. The light tracks your finger, HA sees
 * four calls a second, and the last one is always correct.
 */

export const DEFAULT_INTERVAL_MS = 250;

/**
 * How long a released value outlives the finger, waiting for real state.
 *
 * A commit goes out over the socket and the house answers a beat later; in
 * between, the state batches still carry the OLD level, and a control that
 * follows them snaps back to where it was — then jumps forward again when the
 * echo lands. Shared by the card drag (`dragcontrol.js`) and the slider
 * (`slider.js`) so a blind and a volume pill settle on the same clock.
 */
export const SETTLE_MS = 1200;

/**
 * @param {(value: any) => void} fn
 * @param {number} intervalMs
 * @returns {((value: any) => void) & {flush: () => void, cancel: () => void}}
 */
export function rateLimited(fn, intervalMs = DEFAULT_INTERVAL_MS) {
  let lastCall = 0;
  let timer = null;
  let pendingValue;
  let hasPending = false;

  const invoke = (value) => {
    lastCall = Date.now();
    hasPending = false;
    pendingValue = undefined;
    fn(value);
  };

  const limited = (value) => {
    const elapsed = Date.now() - lastCall;
    pendingValue = value;
    hasPending = true;

    if (elapsed >= intervalMs) {
      invoke(value);
      return;
    }
    if (timer === null) {
      timer = setTimeout(() => {
        timer = null;
        // The trailing call carries the *latest* value, not the one that was
        // current when the timer was set — that is what makes the final
        // position always correct.
        if (hasPending) invoke(pendingValue);
      }, intervalMs - elapsed);
    }
  };

  /** Send the pending value now — call on pointerup so release is instant. */
  limited.flush = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
    if (hasPending) invoke(pendingValue);
  };

  limited.cancel = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
    hasPending = false;
    pendingValue = undefined;
  };

  return limited;
}
