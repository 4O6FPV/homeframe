/**
 * The start-up side of the ok-to-wake clock (#136): the few lines the boot
 * carries. The face itself (runtime/okwake.js) and its styles are fetched on
 * demand, the first time this screen is rested on the clock (core/lazy.js),
 * so a screen without one never draws it and no screen pays for it at start
 * (NFR-2).
 *
 * The server says the clock has the screen with the rest itself: an `okwake`
 * body on the screensaver directive (backend rules/screen.py). A rest without
 * one, a wake by the server and a wake by a touch all take the face down.
 *
 * Nothing here can reach the rest underneath: a face that fails to load or to
 * build is logged, and the screen rests dark as it was told to.
 */

import { lazyPart } from '../core/lazy.js';
import { onWake } from '../core/rest.js';

const facePart = lazyPart('ok-to-wake face', () => import('./okwake.js'));

/**
 * @param {object} [options]
 * @param {{ load: () => Promise<object> }} [options.part] (tests)
 * @param {(listener: () => void) => () => void} [options.woke] the rest ended (tests)
 * @returns {{ onDirective: (directive: object) => void, destroy: () => void }}
 */
export function wireOkWake({ part = facePart, woke = onWake } = {}) {
  let face = null;
  /* The body the screen should be showing; null: none. Kept while the face
   * loads, so the answer that lands is the latest one. */
  let wanted = null;
  let loading = false;
  let stopped = false;

  function apply() {
    if (!face) return;
    if (wanted) face.show(wanted);
    else face.hide();
  }

  function want(body) {
    wanted = body && typeof body === 'object' ? body : null;
    if (face || !wanted || loading || stopped) {
      apply();
      return;
    }
    loading = true;
    part.load()
      .then((loaded) => {
        if (stopped) return;
        face = loaded.createOkWakeFace();
        apply();
      })
      .catch((error) => {
        console.warn('homeframe: ok-to-wake face unavailable', error);
      })
      .finally(() => {
        loading = false;
      });
  }

  // A touch, an alert, an alarm: whatever ends the rest ends the picture.
  const stop = woke(() => want(null));

  return {
    /** Every screensaver directive, on or off. */
    onDirective(directive) {
      try {
        const on = !(directive?.state === 'off' || directive?.state === false);
        want(on ? directive?.okwake : null);
      } catch (error) {
        console.warn('homeframe: ok-to-wake face unavailable', error);
      }
    },
    destroy() {
      stopped = true;
      stop();
      wanted = null;
      face?.destroy();
      face = null;
    },
  };
}
