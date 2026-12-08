/**
 * A screen set to take no touch (the admin's "Ignore touch", issue #222).
 *
 * A panel whose touch chip sends touches nobody made (a clone display on a
 * kernel its driver does not suit) opens tiles by itself and keeps the screen
 * awake. Homeframe cannot fix the panel; it can stop listening to it, so the
 * screen is still a display. The server says so with `hello` and the
 * `ignore_touch` directive (runtime/index.js, boot-directives.js), and this
 * module is loaded only then: it is nothing a first paint needs.
 *
 * Touch is dropped at the window, in the capture phase, before any listener
 * of the page (the idle clock's included, so a phantom touch wakes nothing).
 * A mouse, a pen and a keyboard still work: only what the browser says came
 * from a finger is dropped. The admin's remote tap (the agent's kiosk.py
 * marks `window.__hfRemoteTap` just before it) is let through.
 *
 * The choice is remembered, so a screen that starts with the server away
 * (a cached board) does not listen to its panel until the server answers.
 */

const KEY = 'hf.ignoreTouch';
/** How long after the agent's mark a touch still counts as the remote tap. */
export const REMOTE_TAP_MS = 400;

const TOUCH = ['touchstart', 'touchmove', 'touchend', 'touchcancel'];
const POINTER = [
  'pointerdown', 'pointermove', 'pointerup', 'pointercancel', 'pointerover', 'pointerenter',
  'pointerout', 'pointerleave', 'gotpointercapture', 'lostpointercapture',
  'click', 'dblclick', 'auxclick', 'contextmenu',
];
/** The mouse events a browser makes up after a touch, for pages that only know mice. */
const MOUSE = ['mousedown', 'mousemove', 'mouseup', 'mouseover', 'mouseout', 'mouseenter', 'mouseleave'];

/** Whether an event came from a finger on the glass. */
export function fromTouch(event) {
  if (TOUCH.includes(event.type)) return true;
  if (event.pointerType !== undefined && event.pointerType !== '') return event.pointerType === 'touch';
  return Boolean(event.sourceCapabilities?.firesTouchEvents);
}

/**
 * The guard on one window. `set(on)` turns it on or off; nothing is listened
 * to while it is off.
 */
export function createIgnoreTouch({ win = window, now = () => performance.now() } = {}) {
  let on = false;
  const drop = (event) => {
    if (!fromTouch(event)) return;
    const marked = win.__hfRemoteTap;
    if (typeof marked === 'number' && now() - marked >= 0 && now() - marked < REMOTE_TAP_MS) return;
    event.stopImmediatePropagation();
    if (event.cancelable) event.preventDefault();
  };
  const options = { capture: true, passive: false };
  return {
    get on() { return on; },
    set(next) {
      if (Boolean(next) === on) return;
      on = Boolean(next);
      for (const type of [...TOUCH, ...POINTER, ...MOUSE]) {
        if (on) win.addEventListener(type, drop, options);
        else win.removeEventListener(type, drop, options);
      }
    },
  };
}

let guard = null;

/** The server's word (`true`/`false`), or `undefined` at start: what was last remembered. */
export function setIgnoreTouch(on) {
  let next = on;
  try {
    if (next === undefined) next = localStorage.getItem(KEY) === '1';
    else if (next) localStorage.setItem(KEY, '1');
    else localStorage.removeItem(KEY);
  } catch { /* no storage: the server's word arrives with hello */ }
  guard ??= createIgnoreTouch();
  guard.set(Boolean(next));
  return guard.on;
}
