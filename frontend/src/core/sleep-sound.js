/**
 * What this screen plays through the night (backend alarms/sleep_sounds.py):
 * `{ playing, sound, volume, until, fade_seconds }`. The tablet app plays it;
 * the page only shows it and starts or stops it. Pushed as a `sleep_sound`
 * directive on every change (runtime/boot-directives.js) and answered by every
 * start and stop, so whatever came last is the state.
 */

const listeners = new Set();
let state = { playing: false };

export function setSleepSound(body) {
  if (!body || typeof body !== 'object') return;
  const { type: _type, ...rest } = body;
  state = { ...rest, playing: Boolean(rest.playing) };
  listeners.forEach((fn) => fn(state));
}

export function getSleepSound() {
  return state;
}

/** Called on every change; returns the unsubscribe. */
export function onSleepSound(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
