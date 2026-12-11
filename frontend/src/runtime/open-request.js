/**
 * "Put the calendar on the kitchen screen" (backend voice/actions.py, #131):
 * the server sends this screen an `open` directive, boot-directives.js wakes
 * the screen and passes it on as a `homeframe-open` event, and the window face
 * opens its own sheet for it (pages/window-menu.js openPath).
 *
 * Only what is listed here opens: the directive names a route, never a URL.
 *
 * "Close that" is the other half: a `close` directive closes the sheet that is
 * open on the face, and is nothing when none is. It does not wake the screen.
 */

export const OPEN_EVENT = 'homeframe-open';

/** The window's routes a request may open (backend voice/actions.py `WALL_VIEW`). */
export const OPENABLE = new Set(['calendar', 'weather', 'shopping']);

/** "Close that" (#241): the server's `close` directive, passed on the same way. */
export const CLOSE_EVENT = 'homeframe-close';

/** Pass an `open` directive on to whichever face is mounted. */
export function requestOpen(directive, target = globalThis) {
  const path = String(directive?.path ?? '');
  if (!OPENABLE.has(path)) return false;
  target.dispatchEvent?.(new CustomEvent(OPEN_EVENT, { detail: { path } }));
  return true;
}

/** Call `open(path)` for each request; returns how to stop listening. */
export function onOpenRequest(open, target = globalThis) {
  const handler = (event) => {
    const path = String(event?.detail?.path ?? '');
    if (OPENABLE.has(path)) open(path);
  };
  target.addEventListener?.(OPEN_EVENT, handler);
  return () => target.removeEventListener?.(OPEN_EVENT, handler);
}

/** Pass a `close` directive on to whichever face is mounted. */
export function requestClose(target = globalThis) {
  target.dispatchEvent?.(new CustomEvent(CLOSE_EVENT));
}

/** Call `close()` for each request; returns how to stop listening. */
export function onCloseRequest(close, target = globalThis) {
  const handler = () => close();
  target.addEventListener?.(CLOSE_EVENT, handler);
  return () => target.removeEventListener?.(CLOSE_EVENT, handler);
}
