/**
 * Camera — the open's stopwatch (issue 135): how long from a camera being asked
 * for (a tap, a ring, a tile mounting: `openedAt`, which the tile stamps) to each
 * step on the way to its first frame. Marked by the player (core/player.js),
 * which is loaded on demand, so none of this is in the start-up bundle. Off
 * unless a screen turns it on; then the stopwatch's own code (marks-log.js) is
 * fetched, and until it lands a step costs one storage read.
 *
 * Turn on from the console: `localStorage.setItem('hf-camera-timing', '1')`
 * and reload. Each step is a `performance.mark` (`hf-camera:<camera>:<step>`,
 * visible in a DevTools trace) and one `console.warn` line (the only level the
 * project lets through):
 *
 *   homeframe: camera timing front_door poster +12ms
 *
 * Steps, in the order they happen on a screen: `open` (zero), `start` (the
 * player has its code and begins), `offer` (the WebRTC offer is made), `answer`
 * (the server answered it), `track` (media arrived), `transport` (the rung that
 * took hold, named) and `frame` (the first decoded frame: the poster fades).
 */

let log = null;
let on = null;

function enabled() {
  if (on === null) {
    try {
      on = globalThis.localStorage?.getItem('hf-camera-timing') === '1';
    } catch {
      on = false;
    }
    if (on) import('./marks-log.js').then((m) => { log = m.marksLog; });
  }
  return on;
}

export const marks = {
  open(camera, at) {
    if (enabled()) log?.open(camera, at);
  },
  mark(camera, step, detail = '') {
    if (enabled()) log?.mark(camera, step, detail);
  },
};
