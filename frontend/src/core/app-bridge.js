/**
 * The Homeframe Android app around this board, when it is someone's own
 * (tv-app/tablet Personal.kt, #127): the app puts `window.HomeframeApp` in its
 * board's page, with one thing to ask for: its own Settings screen.
 *
 * Since #269 the app's object is a web message listener the WebView puts only in
 * the server's own pages (never a custom tile's frame or another site), asked
 * with `postMessage('openSettings')`. An older app's object has `openSettings()`
 * itself: both are asked the same way here.
 *
 * Only the personal app has it. A room's screen (the same app as a wall, a Pi,
 * a TV, a browser) has no such object, so nothing here is ever offered there:
 * a wall keeps its hidden exit and its PIN.
 */

const OPEN_SETTINGS = 'openSettings';

const bridge = (host) => {
  try {
    const app = host?.HomeframeApp;
    if (!app || typeof app !== 'object') return null;
    return typeof app.openSettings === 'function' || typeof app.postMessage === 'function' ? app : null;
  } catch {
    return null;
  }
};

/** Is this board inside someone's own Homeframe app, which can show its settings? */
export function canOpenAppSettings(host = globalThis) {
  return bridge(host) !== null;
}

/** Ask the app for its Settings screen. False when there is no app to ask, or it refused. */
export function openAppSettings(host = globalThis) {
  const app = bridge(host);
  if (!app) return false;
  try {
    // Called on the object itself: a WebView's injected object refuses a detached method.
    if (typeof app.openSettings === 'function') app.openSettings();
    else app.postMessage(OPEN_SETTINGS);
    return true;
  } catch {
    return false;
  }
}
