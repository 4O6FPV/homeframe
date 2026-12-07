/**
 * The Homeframe Android app around this board, when it is someone's own
 * (tv-app/tablet Personal.kt, #127): the app puts `window.HomeframeApp` in its
 * board's page, with one thing to ask for: its own Settings screen.
 *
 * Only the personal app has it. A room's screen (the same app as a wall, a Pi,
 * a TV, a browser) has no such object, so nothing here is ever offered there:
 * a wall keeps its hidden exit and its PIN.
 */

const bridge = (host) => {
  try {
    const app = host?.HomeframeApp;
    return app && typeof app.openSettings === 'function' ? app : null;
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
    app.openSettings();
    return true;
  } catch {
    return false;
  }
}
