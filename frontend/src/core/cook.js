/**
 * Cook mode's state, as the server keeps it (backend cook/service.py): which
 * steps of which recipe are done, and the kitchen's timers.
 *
 * A module-level cache like the alerts' and the notes', for the same reason:
 * a recipe can be open on two surfaces of one screen (the Recipes page and the
 * meal plan), and every screen in the kitchen is pushed the same `cook` body
 * (runtime/boot-directives.js). Whatever answered last — a push, or the reply
 * to this screen's own tap — is the state; an answer stamped older than the
 * one held is a reply that crossed a push on the way and is dropped.
 *
 * Countdowns are worked out here from when a timer ends, on the server's
 * clock: `now` in every body says how far this screen's clock is from it, so a
 * tablet whose clock is a minute out still goes off with the wall.
 */

const listeners = new Set();

let state = { progress: {}, timers: [], now: 0, stale_hours: 12 };
/** Server clock minus this screen's, in seconds. */
let skew = 0;

/** Take a cook body (a push, or a reply). Returns whether it was taken. */
export function setCook(body, nowMs = Date.now()) {
  if (!body || typeof body !== 'object') return false;
  const stamp = Number(body.now) || 0;
  if (stamp && stamp < state.now) return false;
  state = {
    progress: body.progress && typeof body.progress === 'object' ? body.progress : {},
    timers: Array.isArray(body.timers) ? body.timers : [],
    now: stamp,
    stale_hours: Number(body.stale_hours) || 12,
  };
  if (stamp) skew = stamp - nowMs / 1000;
  for (const listener of [...listeners]) {
    try {
      listener(state);
    } catch (error) {
      console.error('homeframe: cook listener threw', error);
    }
  }
  return true;
}

export function getCook() {
  return state;
}

/** Called with the state on every change. Returns an unsubscribe. */
export function onCook(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The step numbers done on this recipe, as a Set. */
export function doneSteps(slug, cook = state) {
  return new Set(cook.progress?.[slug]?.done ?? []);
}

/** The first step not done, or -1 when every step of `count` is. */
export function nextStep(done, count) {
  for (let index = 0; index < count; index += 1) if (!done.has(index)) return index;
  return -1;
}

/** Seconds left on a timer now: from its end while running, held while paused. */
export function timerLeft(timer, nowMs = Date.now()) {
  if (!timer) return 0;
  if (timer.state === 'running') return Math.max(0, Number(timer.ends_at) - (nowMs / 1000 + skew));
  if (timer.state === 'paused') return Math.max(0, Number(timer.remaining) || 0);
  return 0;
}

/** For the tests: forget everything. */
export function resetCook() {
  state = { progress: {}, timers: [], now: 0, stale_hours: 12 };
  skew = 0;
  listeners.clear();
}
