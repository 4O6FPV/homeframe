/**
 * Somebody at the tablet, from the tablet's own senses (Fully Kiosk, or the
 * Homeframe tablet app).
 *
 * The living-room tablet rests on its photos and is meant to wake as somebody
 * comes up to it or picks it up, as it did under Fully's own screensaver. Fully
 * still watches for that — a face on its camera (motion "only with faces", so
 * the TV's flicker across the room is not somebody), the proximity sensor, and
 * the accelerometer — but its events only ever stopped *its* screensaver, which
 * the server now keeps off (fully/bridge.py) because the page rests itself.
 * The room's motion sensor (`wake_on`) still wakes it through the server; this
 * is the nearer, quicker half, straight from the glass (2026-10-29).
 *
 * Fully runs a bound event's handler as page script, by name: the handler is a
 * global, and `fully.bind` takes the code that calls it.
 *
 * The Homeframe tablet app (docs/TABLET-APP.md) senses on the device too and
 * says so with a `homeframe-sensed` window event whose `detail.kind` names
 * what it saw (`face`, `movement`, `proximity`). Same path from there on.
 */

const HANDLER = '__hdFullySensed';
const EVENTS = ['onMotion', 'onMovement'];
export const APP_EVENT = 'homeframe-sensed';

/** Calls `onSensed(kind)` when the tablet senses somebody; a no-op elsewhere. Returns the unbind. */
export function bindFullyWake(onSensed, { fully = globalThis.fully, target = globalThis } = {}) {
  const fromApp = (event) => onSensed(String(event?.detail?.kind || 'sensed'));
  const listening = typeof target?.addEventListener === 'function';
  if (listening) target.addEventListener(APP_EVENT, fromApp);
  const unlisten = () => {
    if (listening) target.removeEventListener(APP_EVENT, fromApp);
  };
  if (typeof fully?.bind !== 'function') return unlisten;
  target[HANDLER] = (kind) => onSensed(kind);
  for (const event of EVENTS) {
    try {
      fully.bind(event, `window.${HANDLER} && window.${HANDLER}('${event}');`);
    } catch {
      // An older Fully without this event: the server's motion sensor still wakes it.
    }
  }
  return () => {
    target[HANDLER] = () => {};
    unlisten();
  };
}
