/**
 * Live presence switching, the runtime half (#75) — the phone follows the house.
 *
 * The backend's `PresenceSwitchWatcher` (rules/presence_switch.py) re-resolves
 * a signed-in viewer whenever a person entity resolution consults moves, and
 * sends `{type: "presence_reroute", dashboard_id}` down the viewer's directive
 * key. What the page does with it is deliberately small: go back to `/panel`
 * and let the server's 303 answer again. The id in the directive is carried so
 * a page already showing the answer can drop it — navigating straight to it
 * would make the runtime a second resolver, and two resolvers is how the phone
 * and the server come to disagree about where the phone belongs.
 *
 * Two entrances, one exit. The directive covers the phone that is awake when
 * the household moves. The resume check covers the one that was in a pocket:
 * a suspended browser holds no socket, so the directive went to nobody, and
 * the phone that surfaces after a commute is still showing where you were.
 * Each entrance exists to catch what the other misses, so both share one
 * latch — a resume racing the reconnect's own directive must not turn one
 * navigation into two.
 *
 * A sheet in use is never navigated away (UI-STANDARDS TCH-7, USE-CASES
 * UC-05): a reroute that arrives while one is open waits for it to close, and
 * says so in one line ("You've left home — your away board opens when you
 * close this"), so the person knows why it will move and that nothing is
 * lost. If the answer moves back before then (a flap, a quick return), the
 * wait is simply dropped. When the page does move, the next page says why in
 * one status line (`takeArrival`), and on a phone the move is one cross-fade
 * (runtime/css/motion.css, cross-document view transitions).
 *
 * None of this exists for walls. A wall is steered by the rules engine and
 * the resolver's reassignments, never by who is signed in; its device token
 * is what identifies it (`isViewerSession`), and a kiosk with one behaves
 * exactly as it did before this module was wired.
 */

import { withBase } from '../core/base.js';

/* How long a phone may sit hidden before surfacing means re-asking. Under
 * this, a tab switch or the screen blanking mid-use — reloading the board for
 * those is churn over nothing. Over it, the phone has plausibly moved, and it
 * is exactly the window the directive cannot cover: a suspended browser has
 * no socket to receive one. */
export const RESUME_MIN_HIDDEN_MS = 5 * 60 * 1000;

/**
 * Which side of the glass this document is.
 *
 * A wall panel carries its device token: `panel_id` in the injected config
 * once the server has authenticated it (api/runtime.py puts it there for no
 * one else), or the `?token=` a first boot arrives with before the cookie
 * exists. A signed-in phone has neither — its identity is a session cookie
 * the page cannot read, so the absence of both markers is the whole test.
 */
export function isViewerSession({ panelId = null, token = null } = {}) {
  return !panelId && !token;
}

/* What the person reads, by the server's `why` (rules/presence_switch.py):
 * `away` / `home` when their own away board decided it, absent otherwise. */
const WAITING = {
  away: 'You’ve left home — your away board opens when you close this',
  home: 'You’re home — your home board opens when you close this',
};
const WAITING_ANY = 'Your board has changed — it opens when you close this';
const ARRIVED = {
  away: 'You’re away — this is your away board',
  home: 'Welcome home — this is your home board',
};

export function waitingLine(why) {
  return WAITING[why] ?? WAITING_ANY;
}

/* The reason rides to the next page in session storage, for one load only. */
const ARRIVAL_KEY = 'hd.reroute';
const ARRIVAL_FRESH_MS = 60 * 1000;

/**
 * The line the page a reroute landed on shows, once — or null.
 *
 * Fresh only (a minute): a reason left behind by a navigation that never
 * landed must not greet a later, unrelated load.
 */
export function takeArrival(storage, now = Date.now()) {
  let record = null;
  try {
    const raw = storage?.getItem(ARRIVAL_KEY);
    if (raw) {
      storage.removeItem(ARRIVAL_KEY);
      record = JSON.parse(raw);
    }
  } catch {
    return null;
  }
  if (!record || typeof record.at !== 'number' || now - record.at > ARRIVAL_FRESH_MS) return null;
  return ARRIVED[record.why] ?? null;
}

function rememberArrival(storage, why, now) {
  if (!why) return;
  try {
    storage?.setItem(ARRIVAL_KEY, JSON.stringify({ why, at: now }));
  } catch {
    // Storage blocked: the move still happens, just without its sentence.
  }
}

/**
 * @param {object} options
 * @param {boolean} options.viewer — this document's identity, fixed for its
 *   lifetime: identity cannot change without a page load.
 * @param {() => boolean} options.held — whether the profile is in a hand
 *   (`scrolls(profile)`); read live because the profile arrives over `hello`.
 * @param {string} options.showing — the dashboard id this page is on.
 * @param {{run: (reason: string, fn: () => void) => void}} options.gate — the
 *   mount gate, so a navigation cannot detach the document under a finger.
 * @param {(url: string) => void} options.navigate — `location.assign`.
 * @param {(url: string) => void} options.replace — `location.replace`.
 * @param {() => boolean} [options.busy] — a sheet (detail screen or window
 *   sheet) is open: the move waits for it to close.
 * @param {(changed: () => void) => (() => void)} [options.watchBusy] — calls
 *   `changed` when sheets open or close; returns the unsubscribe.
 * @param {(message: string) => void} [options.note] — a status line.
 * @param {Storage|null} [options.storage] — carries `why` to the next page.
 */
export function createPresenceReroute({
  viewer,
  held,
  showing,
  gate,
  navigate,
  replace,
  now = () => Date.now(),
  doc = document,
  busy = () => false,
  watchBusy = () => () => {},
  note = () => {},
  storage = null,
}) {
  // The shared latch: one navigation per page lifetime, whichever entrance
  // asks first. Reset only when a move waiting on a sheet is called off
  // because the answer came back to this page.
  let sent = false;
  // The latest reason the server gave, so the line the next page shows is the
  // final answer, not the first of a flap.
  let why = null;
  // A move waiting for a sheet to close: its unsubscribe, else null.
  let waiting = null;

  const leave = (jump) => {
    rememberArrival(storage, why, now());
    // Through the gate: a navigation mid-gesture is the remount bug in its
    // final form — it detaches the entire document under the finger.
    gate.run('presence-reroute', () => jump(withBase('/panel')));
  };

  const cancelWait = () => {
    if (!waiting) return;
    waiting();
    waiting = null;
    sent = false;
  };
  // Wall clock, not performance.now(): a suspended phone's monotonic clock
  // can pause with it, and "how long was I in the pocket" is a wall question.
  // Seeded when the document is born hidden — a browser restoring tabs in the
  // background — so surfacing much later still counts as a long absence.
  let hiddenAt = doc.visibilityState === 'hidden' ? now() : null;

  const go = (jump) => {
    if (sent) return;
    sent = true;
    if (!busy()) {
      leave(jump);
      return;
    }
    // A sheet is in use: never close it under the hand (TCH-7). Say why the
    // board will move, and move when the sheet goes.
    note(waitingLine(why));
    waiting = watchBusy(() => {
      if (busy() || !waiting) return;
      waiting();
      waiting = null;
      leave(jump);
    });
  };

  const onVisibility = () => {
    if (doc.visibilityState === 'hidden') {
      if (hiddenAt === null) hiddenAt = now();
      return;
    }
    const hiddenFor = hiddenAt === null ? 0 : now() - hiddenAt;
    hiddenAt = null;
    if (hiddenFor < RESUME_MIN_HIDDEN_MS) return;
    // Only a phone in a hand: a wall never hides, a desk browser's tab going
    // to the back is not a commute, and neither may be navigated for it.
    if (!viewer || !held()) return;
    // `replace`, not `assign`: the stale board must not sit in history behind
    // the fresh one, or the back gesture returns the phone to exactly the
    // staleness this check exists to clear.
    go(replace);
  };

  doc.addEventListener('visibilitychange', onVisibility);

  return {
    /** The server said this viewer's resolution moved. */
    onDirective(directive) {
      // A wall must be provably deaf to this, even though the watcher never
      // aims at bare panel keys: the guard here is what keeps a kiosk
      // byte-identical if the server-side promise ever slips.
      if (!viewer) return;
      // Already there — the reconnect window, where the server compared
      // against a socket that has since been replaced by this page. Or the
      // answer came back here while a move waited on a sheet: call it off.
      if (directive?.dashboard_id && directive.dashboard_id === showing) {
        cancelWait();
        return;
      }
      why = directive?.why ?? null;
      go(navigate);
    },
  };
}
