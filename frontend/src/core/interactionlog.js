/**
 * A flight recorder for touches, living inside the app so it survives a reload.
 *
 * Built after the standalone version failed at the one job it had. It was
 * injected over CDP, the user was asked to go and use the panel, and then four
 * deploys reloaded the page and wiped it — so when the report was finally read
 * it contained nothing but the tester's own taps. A diagnostic that a reload can
 * silently disarm is worse than none: it produces a clean-looking report about
 * an experiment that never ran.
 *
 * So the recorder ships with the runtime and arms itself from `localStorage`,
 * which a reload does not touch. Turning it on is one line in a console or one
 * CDP call, and it then keeps recording for days across restarts, kiosk
 * relaunches and deploys.
 *
 * OFF by default and cheap when off: a single `localStorage` read at boot and
 * nothing else. When on it holds the last 200 interactions, each one the whole
 * story of a tap — what was under the finger, whether it was interactive at
 * all, whether anything reacted, what went out on the wire and how long it took
 * to answer, when the screen changed, and any errors.
 *
 *   localStorage.setItem('hd.log', '1'); location.reload();   // arm
 *   JSON.parse(localStorage.getItem('hd.touchAudit'));        // read
 *   localStorage.removeItem('hd.log');                        // disarm
 */

const FLAG = 'hd.log';
const STORE = 'hd.touchAudit';
const KEEP = 200;

/** Anything a finger can meaningfully land on. */
const INTERACTIVE =
  'button,a,input,select,textarea,[role=button],[role=tab],[role=slider],[onclick]';

const named = (node) => {
  if (!(node instanceof Element)) return '(none)';
  const cls = String(node.className || '').split(' ').filter(Boolean)[0];
  return `${node.tagName.toLowerCase()}${cls ? `.${cls}` : ''}`;
};

/** Is the recorder switched on for this panel? */
export function logging(storage = globalThis.localStorage) {
  try {
    return storage?.getItem(FLAG) === '1';
  } catch {
    // Private mode, or storage disabled by policy. Not an error: it is off.
    return false;
  }
}

/**
 * Start recording, if armed. Safe to call more than once.
 *
 * @returns {boolean} whether it is now recording — so a caller can say so
 *   rather than assume, which is the failure this whole module exists to fix.
 */
export function startInteractionLog({
  doc = globalThis.document,
  storage = globalThis.localStorage,
  now = () => performance.now(),
} = {}) {
  if (!doc || !logging(storage)) return false;
  if (doc.__hdInteractionLog) return true;

  const load = () => {
    try {
      const raw = storage.getItem(STORE);
      return raw ? JSON.parse(raw) : [];
    } catch {
      return [];
    }
  };
  const rows = load();
  const save = () => {
    try {
      storage.setItem(STORE, JSON.stringify(rows.slice(-KEEP)));
    } catch { /* full or unavailable; the in-memory copy still answers */ }
  };
  doc.__hdInteractionLog = rows;

  /* One tap is not one event — it is a story that unfolds over about a second,
   * so the row stays open until it stops. */
  let live = null;

  const open = (event) => {
    const x = Math.round(event.clientX ?? -1);
    const y = Math.round(event.clientY ?? -1);
    const el = doc.elementFromPoint?.(x, y) ?? null;
    const hit = el?.closest?.(INTERACTIVE) ?? null;
    live = {
      at: new Date().toISOString().slice(11, 19),
      t0: now(),
      xy: [x, y],
      page: doc.querySelector('.hd-surface:not([hidden]) .hd-tabs__tab.is-current, .hd-tabs__tab.is-current')?.dataset?.pageId ?? null,
      under: named(el),
      // The distinction that mattered most: a card is not a control, and a tap
      // that lands on one is a layout problem rather than a touch problem.
      control: hit
        ? (hit.getAttribute('aria-label') || hit.textContent || '').trim().slice(0, 34)
        : null,
      interactive: Boolean(hit),
      clickMs: null,
      reactMs: null,
      paintMs: null,
      calls: [],
      errors: [],
    };
  };

  const close = () => {
    if (!live) return;
    delete live.t0;
    rows.push(live);
    save();
    live = null;
  };

  doc.addEventListener('pointerdown', (event) => {
    if (live) close();
    open(event);
  }, true);

  doc.addEventListener('click', (event) => {
    if (!live) open(event);
    live.clickMs = Math.round(now() - live.t0);
    // Whatever the app does in answer lands after this; give it a second.
    setTimeout(close, 1200);
  }, true);

  /* Did anything happen at all? Any DOM change while a tap is in flight counts
   * — a class flipping, a sheet mounting, a number changing. */
  if (typeof MutationObserver === 'function') {
    new MutationObserver(() => {
      if (!live) return;
      if (live.reactMs === null) live.reactMs = Math.round(now() - live.t0);
      if (live.paintMs === null) {
        requestAnimationFrame(() => {
          if (live) live.paintMs = Math.round(now() - live.t0);
        });
      }
    }).observe(doc.documentElement, {
      subtree: true, childList: true, attributes: true, characterData: true,
    });
  }

  return true;
}

/**
 * Watch service calls going out and their answers coming back.
 *
 * Given the connection rather than reaching for it: the socket is private to
 * `connection.js`, and a recorder that monkey-patched `WebSocket.prototype`
 * would change the thing it is measuring.
 */
export function noteServiceCall(what, { doc = globalThis.document } = {}) {
  const rows = doc?.__hdInteractionLog;
  if (!rows) return () => {};
  const started = performance.now();
  const entry = { what, ackMs: null };
  // Attach to whichever tap is open; a call with no tap behind it is still
  // worth seeing, so it goes on the most recent row instead of being dropped.
  const row = rows.length ? rows[rows.length - 1] : null;
  if (row) row.calls.push(entry);
  return (error) => {
    entry.ackMs = Math.round(performance.now() - started);
    if (error) entry.error = String(error?.message ?? error).slice(0, 80);
  };
}
