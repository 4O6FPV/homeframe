/**
 * Numbers that move.
 *
 * Every value on the panel snapped. A light going from 20% to 80% replaced one
 * string with another; a thermostat nudged from 68 to 69 blinked. That is not a
 * missing animation so much as a missing *causal link*: when a number changes
 * instantly you have to work out afterwards that it changed, and which way. A
 * number that travels tells you both before you have read it.
 *
 * It is also the single most reliable "first pass" tell in a UI, because
 * building it requires deciding that the transition between two states is part
 * of the design rather than a gap between two renders.
 *
 * Three properties this has to have on a wall panel, which is why it is thirty
 * lines rather than a dependency:
 *
 *   - **Interruptible.** A held finger on a dimmer produces a new target every
 *     frame. A tween that queues, or that restarts from its origin, produces a
 *     number that lurches backwards.
 *   - **Cheap.** One `requestAnimationFrame` loop per element, cancelled on the
 *     next change, and nothing at all when the value has not moved.
 *   - **Skippable.** A large jump — a panel booting, a page arriving, a sensor
 *     coming back from `unavailable` — should not count up from zero. Counting
 *     is for *changes*; an arrival is not a change.
 */

/** Below this, a change is not worth animating: the eye reads it as instant. */
const MIN_DELTA = 0.5;
/** Above this fraction of the range, it is an arrival rather than a change. */
const JUMP_RATIO = 0.9;

const running = new WeakMap();

function prefersReducedMotion() {
  return (
    typeof matchMedia === 'function' &&
    matchMedia('(prefers-reduced-motion: reduce)').matches
  );
}

function tierIsLow() {
  return document.documentElement?.dataset?.tier === 'low';
}

/**
 * Move `element`'s text from whatever it shows to `value`.
 *
 * @param {HTMLElement} element
 * @param {number} value
 * @param {object} [options]
 * @param {(value: number) => string} [options.format] number → what to show
 * @param {number} [options.duration]
 * @param {number} [options.range] the value's plausible span, for jump
 *   detection — a temperature moving 40 degrees is an arrival, a brightness
 *   moving 40 points is a change
 * @param {(value: number) => void} [options.onFrame] called with the in-flight
 *   value on every frame *and* once with the target on settle, so a shape
 *   beside the number (the ring's arc) can travel with it instead of snapping
 *   ahead — the two disagreeing for a third of a second is worse than neither
 *   moving. Skipped paths (low tier, reduced motion, an arrival) still get
 *   the one settling call, so the shape always lands where the number does.
 */
export function tweenNumber(
  element,
  value,
  { format = String, duration = 420, range = 100, onFrame } = {},
) {
  if (!element) return;
  const target = Number(value);
  if (!Number.isFinite(target)) {
    cancelTween(element);
    element.textContent = format(value);
    return;
  }

  const previous = running.get(element)?.current ?? readNumber(element);
  cancelTween(element);

  const settle = () => {
    element.textContent = format(target);
    onFrame?.(target);
  };

  if (
    previous === null ||
    !Number.isFinite(previous) ||
    Math.abs(target - previous) < MIN_DELTA ||
    Math.abs(target - previous) > range * JUMP_RATIO ||
    prefersReducedMotion() ||
    tierIsLow()
  ) {
    settle();
    return;
  }

  const started = performance.now();
  const state = { current: previous, frame: 0 };
  running.set(element, state);

  const step = (now) => {
    const progress = Math.min(1, (now - started) / duration);
    // The same curve the CSS uses, so a number and the bar beside it arrive
    // together rather than racing.
    const eased = 1 - (1 - progress) ** 3;
    state.current = previous + (target - previous) * eased;
    element.textContent = format(state.current);
    onFrame?.(state.current);
    if (progress < 1) {
      state.frame = requestAnimationFrame(step);
    } else {
      running.delete(element);
      settle();
    }
  };
  state.frame = requestAnimationFrame(step);
}

export function cancelTween(element) {
  const state = running.get(element);
  if (!state) return;
  cancelAnimationFrame(state.frame);
  running.delete(element);
}

/** Whatever number is currently on screen, or null if it is not a number. */
function readNumber(element) {
  const text = element.textContent ?? '';
  const match = text.match(/-?\d+(\.\d+)?/);
  if (!match) return null;
  const parsed = Number(match[0]);
  return Number.isFinite(parsed) ? parsed : null;
}
