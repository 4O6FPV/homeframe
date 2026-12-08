/**
 * The stopwatch itself (see marks.js), loaded only on a screen that
 * turned it on. Its clock, its performance marks and its log are passed in so
 * a test can fake them.
 */

export function createMarks({ now, perf = null, log = null }) {
  const opened = new Map();
  const marks = {
    /** The camera was asked for: zero for its steps. */
    open(camera, at = now()) {
      opened.set(camera, at);
      marks.mark(camera, 'open');
    },
    /** A step reached; `detail` is anything worth printing next to it. */
    mark(camera, step, detail = '') {
      const at = now();
      if (!opened.has(camera)) opened.set(camera, at);
      const ms = Math.round(at - opened.get(camera));
      try {
        perf?.mark?.(`hf-camera:${camera}:${step}`, { detail: { ms, detail } });
      } catch { /* a browser without the options form of mark */ }
      log?.(`homeframe: camera timing ${camera} ${step}${detail ? ` (${detail})` : ''} +${ms}ms`);
    },
  };
  return marks;
}

export const marksLog = createMarks({
  now: () => globalThis.performance?.now?.() ?? Date.now(),
  perf: globalThis.performance,
  log: (line) => console.warn(line),
});
