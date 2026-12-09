/**
 * Whether this screen shows Now Playing (#202): its own switch in the admin
 * (the screen's page), on unless somebody turned it off. The server says so in
 * hello (`now_playing`) and at once when it changes (the `now_playing`
 * directive); the card, the new-track chip and the resting faces' line ask here.
 */

let shown = true;
const listeners = new Set();

/** From hello or the directive: only `false` turns it off. */
export function setNowPlayingShown(value) {
  const next = value !== false;
  if (next === shown) return;
  shown = next;
  for (const fn of [...listeners]) fn(shown);
}

export function nowPlayingShown() {
  return shown;
}

/** Called when the switch changes. Returns an unsubscribe. */
export function onNowPlayingShown(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
