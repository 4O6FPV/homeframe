/**
 * "Put the calendar on the kitchen screen" (backend voice/actions.py, #131):
 * the server sends this screen an `open` directive, boot-directives.js wakes
 * the screen and passes it on as a `homeframe-open` event, and the window face
 * opens its own sheet for it (pages/window-menu.js openPath).
 *
 * Only what is listed here opens: the directive names a route, never a URL.
 */

export const OPEN_EVENT = 'homeframe-open';

/** The window's routes a request may open. */
export const OPENABLE = new Set(['calendar']);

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
