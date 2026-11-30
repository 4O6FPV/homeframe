/**
 * Reloading the panel — when, and how often.
 *
 * A reload used to be instant wherever it came from: a publish, a bundle
 * change seen on reconnect, an admin's button. Under a finger that is a lost
 * tap and a white flash; across the house it is every panel reloading in the
 * same second after a deploy; and a server or bundle that keeps changing its
 * mind is a panel that never stays up long enough to be used.
 *
 * So a reload waits until nobody is using the panel (core/activity.js),
 * optionally after a random delay, and refuses to run a fourth time inside
 * ten minutes — logged, so a loop is visible instead of invisible.
 */

const STORM_KEY = 'hd.reloads';
export const STORM_WINDOW_MS = 10 * 60 * 1000;
export const STORM_LIMIT = 3;

function readLog(storage, now) {
  try {
    const list = JSON.parse(storage?.getItem(STORM_KEY) ?? '[]');
    // Never a stamp from the future: a clock that went back (NTP on a Pi with
    // no RTC) kept it "recent" for as long as the jump, and refused reloads.
    return Array.isArray(list)
      ? list.filter((t) => typeof t === 'number' && now - t < STORM_WINDOW_MS && t <= now + 60_000)
      : [];
  } catch {
    return [];
  }
}

function safeStorage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

/**
 * @param {object} options
 * @param {{ whenIdle: Function }} options.activity
 */
export function createReloader({
  activity,
  storage = safeStorage(),
  reload = () => window.location.reload(),
  random = Math.random,
  now = () => Date.now(),
  setTimer = (fn, ms) => setTimeout(fn, ms),
  log = console,
} = {}) {
  let pending = null;

  const run = (reason) => {
    const t = now();
    const recent = readLog(storage, t);
    if (recent.length >= STORM_LIMIT) {
      log.warn?.(`homeframe: reload (${reason}) refused — ${recent.length} reloads in the last 10 minutes`);
      return false;
    }
    try {
      storage?.setItem(STORM_KEY, JSON.stringify([...recent, t]));
    } catch {
      // Storage full or blocked: reload anyway, unguarded is better than stuck.
    }
    log.warn?.(`homeframe: reloading (${reason})`);
    reload();
    return true;
  };

  return {
    /**
     * Ask for a reload. Idle-gated; `jitterMs` spreads a house-wide reload;
     * `maxWaitMs` bounds how long somebody using the panel can hold it off.
     * A second request while one is pending keeps the first (same reload).
     */
    schedule(reason, { jitterMs = 0, quietMs = 30_000, maxWaitMs = 15 * 60 * 1000 } = {}) {
      if (pending) return false;
      pending = reason;
      const delay = jitterMs > 0 ? Math.round(random() * jitterMs) : 0;
      const wait = (ms) => setTimer(() => {
        activity.whenIdle('reload', () => {
          if (run(reason)) {
            pending = null;
            return;
          }
          /* Refused (the storm guard): a refused *scheduled* reload used to be
           * dropped, and a deploy's new build then waited for the next
           * reconnect to be noticed at all. It is tried again once the oldest
           * reload in the window has aged out. */
          const recent = readLog(storage, now());
          const oldest = recent.length ? Math.min(...recent) : now();
          wait(Math.max(1000, oldest + STORM_WINDOW_MS - now() + 1000));
        }, { quietMs, maxWaitMs });
      }, ms);
      wait(delay);
      return true;
    },
    /** Reload now, still subject to the storm guard (a person pressed a button). */
    now(reason) {
      pending = null;
      return run(reason);
    },
    get pending() {
      return pending;
    },
  };
}
