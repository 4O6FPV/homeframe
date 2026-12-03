/**
 * One shared answer to "is anybody looking at this panel?" — NFR-1, NFR-3.
 *
 * The screensaver already knew: it tells the StreamManager to sleep the moment
 * it takes the glass, because a Pi decoding H.264 into a switched-off backlight
 * is pure waste. But cameras were the only consumer of that knowledge. Every
 * other periodic loader — the calendar, the energy card, the graphs, the
 * sparklines, the weather strip, the logbook, the camera backdrop — kept
 * fetching and painting behind the black layer, some of them for hours a
 * night, every night.
 *
 * `visibilitychange` cannot be the signal here: a kiosk browser stays
 * "visible" while the backlight is off (acknowledged at streams.js), so the
 * document never reports hidden on the one device class this matters most for.
 * The saver is the thing that knows, and it says so the same way it already
 * tells the StreamManager — a direct call on enter and exit.
 *
 * Skipping a tick rather than tearing intervals down is deliberate: waking
 * costs nothing to resume, and a loader that skipped anything refreshes once
 * on wake, so the first thing a returning glance sees is current. A rest
 * shorter than a loader's own cadence earns no refresh — the data is no staler
 * than it would have been awake.
 */

let resting = false;
const wakeListeners = new Set();
const restListeners = new Set();
/* Who rests the glass. null: the screensaver draws its own face (clock,
 * ambient, photos, night). 'window': the window page is on the glass and IS
 * the resting face — photo and time with the controls faded — so idle and
 * awake are one screen rather than two faces swapping (pages/window.js). */
const claims = [];

/** Claim the resting face; returns the release. The newest live claim wins.
 *  Claims are tokens, not names: the renderer mounts a new window before it
 *  destroys the old one, and releasing by name let the old window's destroy
 *  wipe the new one's claim. */
export function setRestFace(name, { photo = 'auto' } = {}) {
  const claim = { name, photo };
  claims.push(claim);
  return () => {
    const at = claims.indexOf(claim);
    if (at !== -1) claims.splice(at, 1);
  };
}

/** The claimed resting face, or null. */
export function restFace() {
  return claims.at(-1)?.name ?? null;
}

/**
 * Does the claimed face rest over its photo, for a saver asked for `asked`?
 * The board can say so ('photo') or not ('dark'); left to 'auto', the panel's
 * own idle mode decides: a panel set to rest on photos (the living-room
 * tablet) rests on the window's photos, still turning, under the clock.
 * The window's dark default had overruled that setting (2026-10-29).
 */
export function restsOnPhoto(asked) {
  const photo = claims.at(-1)?.photo ?? 'auto';
  return photo === 'photo' || (photo === 'auto' && asked === 'photos');
}

/** Told by the screensaver, on enter (true) and exit (false). */
export function setResting(value) {
  const next = Boolean(value);
  if (next === resting) return;
  resting = next;
  // Copied first: a listener that unsubscribes itself mid-notify must not
  // silently skip its neighbor.
  for (const listener of [...(next ? restListeners : wakeListeners)]) {
    try {
      listener();
    } catch (error) {
      // One loader's failed refresh must not stop the others waking.
      console.error('homeframe: wake listener threw', error);
    }
  }
}

/** Whether the panel is resting right now. */
export function isResting() {
  return resting;
}

/** Called when the panel starts resting. Returns an unsubscribe. */
export function onRest(listener) {
  restListeners.add(listener);
  return () => restListeners.delete(listener);
}

/** Called when the panel wakes. Returns an unsubscribe. */
export function onWake(listener) {
  wakeListeners.add(listener);
  return () => wakeListeners.delete(listener);
}

/**
 * `setInterval(load, ms)` for a loader that rests when the panel does.
 *
 * While resting, ticks are skipped and remembered; on wake, one skipped tick
 * is repaid immediately so the face is current when someone is actually
 * looking. Returns a stop function that clears both the interval and the wake
 * subscription — a widget's `_destroy` calls it where it used to call
 * `clearInterval`.
 */
export function restingInterval(load, ms) {
  let missed = false;
  const timer = setInterval(() => {
    if (isResting()) {
      missed = true;
      return;
    }
    load();
  }, ms);
  const offWake = onWake(() => {
    if (!missed) return;
    missed = false;
    load();
  });
  return () => {
    clearInterval(timer);
    offWake();
  };
}
