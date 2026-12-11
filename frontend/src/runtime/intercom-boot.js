/**
 * The intercom's start-up half (runtime/intercom.js is the rest).
 *
 * Most screens never ring in a session, so the card, the bar, the chime and a
 * phone's audio (intercom.js, intercom-audio.js) are a part loaded on demand
 * (core/lazy.js): fetched ahead in idle time after the first paint, and
 * mounted the first time this screen has a call at all. What start-up keeps
 * is small: who may call and the missed calls, asked now, once more soon,
 * every few minutes, and whenever the server says this screen's intercom
 * changed (core/intercom.js holds them for the menu).
 *
 * A ring that beats the fetch ahead (a call in the first moments of a boot)
 * still rings: the call is state (core/intercom.js), so the part is fetched
 * then and paints the call as it stands when it arrives. A fetch that fails is
 * tried again while the call is still there.
 */

import { getIntercom, isActive, onIntercom, setIntercomCall, setIntercomOverview } from '../core/intercom.js';
import { lazyPart } from '../core/lazy.js';

export const intercomPart = lazyPart('intercom', () => import('./intercom.js'));

const REFRESH_MS = 5 * 60_000;
const SOON_MS = 30_000;
export const RETRY_MS = 2_000;

export function wireIntercom({ api = null, part = intercomPart, ...options } = {}) {
  let ui = null;
  let gone = false;
  let waiting = false;
  let retryTimer = null;

  const refresh = () => api?.intercom?.().then(setIntercomOverview, () => {});

  function mount(module) {
    if (ui || gone) return;
    ui = module.createIntercom({ ...options, api, refresh });
    // The call as it stands now: it may have been answered, or ended, meanwhile.
    ui.paint();
  }

  function want() {
    if (ui || gone || waiting || !getIntercom().call) return;
    if (part.loaded) {
      mount(part.loaded);
      return;
    }
    waiting = true;
    part.load().then((module) => {
      waiting = false;
      mount(module);
    }, (error) => {
      waiting = false;
      console.error('homeframe: the intercom could not be loaded', error);
      // Still ringing or talking: try again, so the card is not lost to one bad fetch.
      clearTimeout(retryTimer);
      if (!gone && isActive(getIntercom().call)) retryTimer = setTimeout(want, RETRY_MS);
    });
  }

  const unlisten = onIntercom(want);
  refresh();
  // Once more soon after: a page that loads before the tablet app has said it
  // can talk asks too early and kept no Intercom entry for five minutes.
  const soonTimer = setTimeout(refresh, SOON_MS);
  const refreshTimer = setInterval(refresh, REFRESH_MS);
  want();

  return {
    /** The card and bar, once a call has mounted them; null before. */
    get root() {
      return ui?.root ?? null;
    },
    refresh,
    /** An `intercom` directive: a call's news, or `refresh` (this screen's
     * Intercom switch or its microphone changed: ask again who it can call). */
    heard(directive) {
      if (directive?.refresh) refresh();
      else setIntercomCall(directive?.call);
    },
    destroy() {
      gone = true;
      unlisten();
      clearTimeout(soonTimer);
      clearInterval(refreshTimer);
      clearTimeout(retryTimer);
      ui?.destroy();
      ui = null;
    },
  };
}
