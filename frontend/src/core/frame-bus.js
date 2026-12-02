/**
 * What the server tells a Frame (core/frames.py), from the directive stream
 * (runtime/boot-directives.js) to the Frame's face (pages/frame.js).
 *
 * Three kinds: `frame` (next, previous, pause, resume, photos), and the two
 * a screen's agent acts on that a Frame on a monitor with no backlight to set
 * must draw itself: `brightness` (a level) and `screen_power` (on: the day
 * level back).
 */

const listeners = new Set();

/** Hand a directive to whoever listens (the mounted Frame, if any). */
export function sendToFrame(directive) {
  for (const listener of [...listeners]) {
    try {
      listener(directive);
    } catch (error) {
      console.error('homeframe: frame listener threw', error);
    }
  }
}

/** Listen; returns the unsubscribe. */
export function onFrameDirective(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
