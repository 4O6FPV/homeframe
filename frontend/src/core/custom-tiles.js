/**
 * Custom tiles (#42, docs/CUSTOM-TILES.md): the board's side of the bridge to
 * a tile's sandboxed frame.
 *
 * A custom tile is code that did not come with Homeframe, and this module
 * treats it as hostile. The tile runs in a frame with an opaque origin and no
 * network (backend/homeframe/tiles/frame.py); the only thing it can do is
 * post messages down one port. Everything it posts is checked here before the
 * board acts on it, and everything it is told is built here from what an
 * admin gave it (the placement the server hands the screen, `served` in
 * backend/homeframe/tiles/grants.py): the states of its own entities, with
 * only the attributes its manifest named, and nothing else of the house.
 *
 * The server checks every call again (api/panel_ws/services.py); nothing here
 * is the only guard on an action. What only this side can hold is the budget:
 * how long a tile may take to start, how fast it may talk, and whether it
 * still answers. A tile that breaks it is stopped, replaced with a plain card,
 * and the admin is told (pages/window-custom.js).
 *
 * Plain functions and injected timers, no DOM: tested in
 * custom-tiles.test.js; the frame and the card are pages/window-custom.js.
 */

/** The tile API this board speaks (the manifest's `api`). */
export const API = 2;

/** Why a tile is stopped (the server's `Reason`, api/custom_tiles.py). */
export const REASONS = ['load', 'unresponsive', 'flood', 'protocol', 'navigation', 'crash'];

/** The performance budget of one tile on one screen. */
export const BUDGET = {
  // From the frame being made to the tile's hello.
  loadMs: 6000,
  // A ping this often; two in a row unanswered and the tile is stopped.
  pingMs: 5000,
  missedPings: 2,
  // Messages from the tile, of any kind: more than this in the window is a flood.
  messages: 40,
  messagesWindowMs: 10_000,
  // Calls: refused past this (the tile is told), never queued.
  calls: 10,
  callsWindowMs: 10_000,
  // Messages that are not the protocol: this many and the tile is stopped.
  strikes: 3,
  // States are sent at most this often, the latest of each entity only.
  stateMs: 250,
  // After a stop for not answering, the tile stays off this screen this long.
  offMs: 60 * 60_000,
  // The page died twice with the tile running, this close together: the tile is taken to be why.
  diedWindowMs: 10 * 60_000,
};

/** The reasons the frame itself may give for ending a tile. */
const FRAME_STOPS = ['load', 'unresponsive', 'flood', 'protocol'];
const SLOT = /^[a-z][a-z0-9_]{0,31}$/;
const ACTION = /^[a-z_]{1,40}\.[a-z_]{1,40}$/;
const MAX_STRING = 64;
const MAX_ID = 1_000_000_000;

/** A tile's key in the arrangement and its place in the row: the board's tiles, then its custom tiles. */
export function withCustomTiles(config = {}, placements = null) {
  const list = (Array.isArray(placements) ? placements : []).filter((p) => p && typeof p.id === 'string');
  if (!list.length) return config;
  const tiles = list.map((placement) => ({
    kind: 'custom',
    custom: placement.id,
    label: typeof placement.label === 'string' ? placement.label : '',
    placement,
  }));
  return { ...config, tiles: [...(config.tiles ?? []), ...tiles] };
}

/** Whether this browser can hold a tile in a sandbox at all; without one, no tile runs. */
export function canSandbox(win = globalThis) {
  try {
    const proto = win.HTMLIFrameElement?.prototype;
    return Boolean(
      proto && 'sandbox' in proto && 'srcdoc' in proto && typeof win.MessageChannel === 'function'
      // The tile's code runs in a worker inside the frame, started from a blob.
      && typeof win.Worker === 'function' && typeof win.Blob === 'function' && typeof win.URL?.createObjectURL === 'function',
    );
  } catch {
    return false;
  }
}

/**
 * WebKit (Safari, and every browser on an iPad or iPhone): no tile runs there.
 * WebKit opens a connection to the server a `<link rel="preconnect">` in the
 * frame's page names, whatever the frame's policy and sandbox say, and a host
 * name alone can carry data (docs/CUSTOM-TILES.md, #269). No feature is
 * both unique to WebKit and present in every build of it (iOS, Safari on a
 * Mac, Playwright's WebKit), so this reads the user agent: WebKit says
 * AppleWebKit and, unlike every Chromium-based
 * browser and web view, no Chrome. `GestureEvent` (WebKit on iOS only) catches
 * an iPad asking for the desktop site under another name. Unsure: WebKit.
 */
export function isWebKit(win = globalThis) {
  try {
    if (typeof win.GestureEvent === 'function') return true;
    const ua = String(win.navigator?.userAgent ?? '');
    return /AppleWebKit\//.test(ua) && !/(Chrome|Chromium|Edg|OPR|SamsungBrowser)\//.test(ua);
  } catch {
    return true;
  }
}

/**
 * Android's WebView (the tablet app, and any other app showing a board): no
 * tile runs there either. Run in the tablet app's WebView (scripts/tiles-webview.sh,
 * #269), Android System WebView 113 does what WebKit does: it opens a
 * connection to the server a `<link rel="preconnect">` or a link to a new
 * window in the frame's page names, whatever the frame's policy and sandbox
 * say (docs/CUSTOM-TILES.md, "Not in Android's WebView"). Told by its user
 * agent: `; wv)`, or the `Version/4.0 Chrome/` of a WebView too old to say it.
 */
export function isAndroidWebView(win = globalThis) {
  try {
    const ua = String(win.navigator?.userAgent ?? '');
    return /Android/.test(ua) && (/; wv\)/.test(ua) || /Version\/[\d.]+ Chrome\//.test(ua));
  } catch {
    return true;
  }
}

/** Where no tile runs yet: WebKit and Android's WebView (each said above). */
export function tilesOffHere(win = globalThis) {
  return isWebKit(win) || isAndroidWebView(win);
}

/**
 * Where a message to the board's window came from, for one tile's frame:
 * `relay` (the frame itself: Homeframe's relay, the only window the board
 * listens to), `inside` (the tile's own document, or a frame it made: it has
 * a port to talk down and nothing to say here), or null (not this tile's).
 *
 * A tile can name the board's window (`top`) and post to it as fast as it can
 * run. Those messages are not on its port, so the port's budget never counted
 * them, and every one is an event on the board's thread: the board stops a
 * tile at the first.
 */
export function messageFrom(source, frameWindow) {
  if (!source || !frameWindow) return null;
  if (source === frameWindow) return 'relay';
  try {
    // `parent` is one of the few things readable on another origin's window.
    let at = source;
    for (let depth = 0; depth < 8 && at && at.parent && at.parent !== at; depth += 1) {
      at = at.parent;
      if (at === frameWindow) return 'inside';
    }
  } catch {
    /* a window that is gone */
  }
  return null;
}

/**
 * One entity as its tile sees it: its kind, the state, its name and unit, when
 * it last changed, and only the attributes the manifest named. No entity id:
 * a tile knows its entities by the names its manifest gave them.
 */
export function slotState(spec, raw) {
  if (!raw || typeof raw !== 'object') return null;
  const all = raw.attributes && typeof raw.attributes === 'object' ? raw.attributes : {};
  const attributes = {};
  for (const name of Array.isArray(spec?.attributes) ? spec.attributes : []) {
    if (typeof name === 'string' && Object.hasOwn(all, name)) attributes[name] = plain(all[name], 0);
  }
  return {
    // The kind of thing an admin chose (`light`, `switch`): a tile whose entity
    // takes several kinds needs it to ask for the right action.
    domain: typeof spec?.entity === 'string' ? spec.entity.split('.')[0] : '',
    state: raw.state == null ? null : String(raw.state),
    name: typeof all.friendly_name === 'string' ? all.friendly_name : '',
    unit: typeof all.unit_of_measurement === 'string' ? all.unit_of_measurement : '',
    changed: typeof raw.last_changed === 'string' ? raw.last_changed : null,
    attributes,
  };
}

/** A value that survives a structured clone and stays small: no functions, no depth past 3. */
function plain(value, depth) {
  if (value === null || typeof value === 'boolean') return value;
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  if (typeof value === 'string') return value.slice(0, 2000);
  if (depth >= 3) return null;
  if (Array.isArray(value)) return value.slice(0, 64).map((item) => plain(item, depth + 1));
  if (typeof value === 'object') {
    const out = {};
    for (const key of Object.keys(value).slice(0, 64)) out[key] = plain(value[key], depth + 1);
    return out;
  }
  return null;
}

const isObject = (value) => Boolean(value) && typeof value === 'object' && !Array.isArray(value);

/** Whether a call's data is only what the action takes, each a plain value of its kind. */
function dataOk(data, takes) {
  if (data === undefined || data === null) return true;
  if (!isObject(data)) return false;
  for (const [key, value] of Object.entries(data)) {
    const kind = Object.hasOwn(takes, key) ? takes[key] : null;
    if (kind === 'boolean') {
      if (typeof value !== 'boolean') return false;
    } else if (kind === 'number') {
      if (typeof value !== 'number' || !Number.isFinite(value) || Math.abs(value) > 1_000_000) return false;
    } else if (kind === 'string') {
      if (typeof value !== 'string' || !value || value.length > MAX_STRING) return false;
    } else return false;
  }
  return true;
}

/**
 * A message from a tile, checked against the protocol and the tile's grant.
 * `{ ok: true, message }` carries a copy with only the known fields;
 * `{ ok: false, why }` says what was wrong (`protocol`: not the protocol at
 * all; `not_allowed`: a well-formed call for something the tile was not
 * given, which is answered, not punished).
 */
export function checkMessage(raw, placement) {
  if (!isObject(raw) || raw.v !== API || typeof raw.type !== 'string') return { ok: false, why: 'protocol' };
  if (raw.type === 'hello') {
    if (!Number.isInteger(raw.api)) return { ok: false, why: 'protocol' };
    return { ok: true, message: { type: 'hello', api: raw.api } };
  }
  if (raw.type === 'pong') {
    if (!Number.isInteger(raw.n)) return { ok: false, why: 'protocol' };
    return { ok: true, message: { type: 'pong', n: raw.n } };
  }
  if (raw.type === 'stop') {
    // The frame's own keeper (assets/host.js) terminated the tile's worker.
    if (!FRAME_STOPS.includes(raw.reason)) return { ok: false, why: 'protocol' };
    return { ok: true, message: { type: 'stop', reason: raw.reason } };
  }
  if (raw.type === 'call') {
    if (!Number.isInteger(raw.id) || raw.id < 1 || raw.id > MAX_ID) return { ok: false, why: 'protocol' };
    if (typeof raw.slot !== 'string' || !SLOT.test(raw.slot)) return { ok: false, why: 'protocol' };
    if (typeof raw.action !== 'string' || !ACTION.test(raw.action)) return { ok: false, why: 'protocol' };
    const slots = isObject(placement?.slots) ? placement.slots : {};
    const slot = Object.hasOwn(slots, raw.slot) ? slots[raw.slot] : null;
    const actions = isObject(slot?.actions) ? slot.actions : {};
    const takes = Object.hasOwn(actions, raw.action) ? actions[raw.action] : null;
    if (!slot || typeof slot.entity !== 'string' || !isObject(takes) || !dataOk(raw.data, takes)) {
      return { ok: false, why: 'not_allowed', id: raw.id };
    }
    const data = {};
    for (const [key, value] of Object.entries(raw.data ?? {})) data[key] = value;
    return { ok: true, message: { type: 'call', id: raw.id, slot: raw.slot, action: raw.action, data, entity: slot.entity } };
  }
  return { ok: false, why: 'protocol' };
}

/** At most `limit` in any `windowMs`: `take()` says whether this one fits. */
export function createBudget(limit, windowMs, now = Date.now) {
  const taken = [];
  return {
    take() {
      const at = now();
      while (taken.length && at - taken[0] >= windowMs) taken.shift();
      if (taken.length >= limit) return false;
      taken.push(at);
      return true;
    },
  };
}

/* --- a tile that froze the page ------------------------------------------- */

const keyOf = (placement) => `${placement.tile}:${placement.hash}`;
const LOADING = 'hf-tile-loading:';
const OFF = 'hf-tile-off:';
const RUNNING = 'hf-tile-running:';
const DIED = 'hf-tile-died:';

/**
 * A tile's frame may share the page's thread (an old WebView, a small tablet):
 * a tile in a tight loop then freezes the board, watchdog and all. So a tile
 * is marked "loading" until it has answered its first ping, and the mark is
 * taken away when it does or the page leaves normally. A mark still there at
 * the next start means the page died with the tile unproven: the tile is kept
 * off this screen for a while, and the admin is told.
 *
 * A tile in a worker cannot freeze the page, but it can take memory until the
 * browser ends the page, and nothing on a page can cap that. So a tile is also
 * marked "running" for as long as it runs, and the mark is taken away when it
 * is stopped or the page leaves normally. One mark left behind is not held
 * against it (a power cut, a browser that was ended, a second tab). Two inside
 * `diedWindowMs` is a page that keeps dying with this tile on it: the same
 * verdict, so a screen that reloads after a crash gets its board back at the
 * second reload instead of never.
 */
export function crashGuard(placement, storage, now = Date.now) {
  const key = keyOf(placement);
  const read = (name) => {
    try {
      return storage?.getItem(name) ?? null;
    } catch {
      return null;
    }
  };
  const write = (name, value) => {
    try {
      if (value === null) storage?.removeItem(name);
      else storage?.setItem(name, value);
    } catch {
      /* no storage: the watchdog still stops a tile that answers nothing */
    }
  };
  return {
    /** `crash` when the last page died with this tile unproven, `off` while it is kept off, else null. */
    verdict() {
      if (read(LOADING + key) !== null) {
        write(LOADING + key, null);
        write(OFF + key, String(now()));
        return 'crash';
      }
      if (read(RUNNING + key) !== null) {
        write(RUNNING + key, null);
        const before = Number(read(DIED + key));
        if (Number.isFinite(before) && before > 0 && now() - before < BUDGET.diedWindowMs) {
          write(DIED + key, null);
          write(OFF + key, String(now()));
          return 'crash';
        }
        write(DIED + key, String(now()));
      }
      const since = Number(read(OFF + key));
      if (Number.isFinite(since) && since > 0) {
        if (now() - since < BUDGET.offMs) return 'off';
        write(OFF + key, null);
      }
      return null;
    },
    loading: () => write(LOADING + key, String(now())),
    proven: () => write(LOADING + key, null),
    keepOff: () => write(OFF + key, String(now())),
    running: () => write(RUNNING + key, String(now())),
    left: () => write(RUNNING + key, null),
  };
}

/* --- the bridge ----------------------------------------------------------- */

/**
 * The board's end of one tile's port.
 *
 * @param {object} o
 * @param {object} o.placement  the tile as the server handed it (`served`)
 * @param {{ postMessage: (m: object) => void }} o.port
 * @param {(domain: string, service: string, options: object) => Promise<unknown>} o.callService
 * @param {(reason: string) => void} o.onStop  called once, when the tile is stopped
 * @param {() => object} [o.context]  `{ size, locale, theme }` as of now
 * @param {() => void} [o.onProven]  the tile answered its first ping
 * @param {() => boolean} [o.attached]  whether the tile's frame is on the glass now;
 *   while it is not (the row swapped, the page hidden), a missing answer is not counted
 */
export function createBridge({
  placement, port, callService, onStop, context = () => ({}), onProven = () => {}, attached = () => true,
  now = Date.now, setTimer = (fn, ms) => setTimeout(fn, ms), clearTimer = (id) => clearTimeout(id),
}) {
  const messages = createBudget(BUDGET.messages, BUDGET.messagesWindowMs, now);
  const calls = createBudget(BUDGET.calls, BUDGET.callsWindowMs, now);
  const slots = isObject(placement.slots) ? placement.slots : {};
  const sent = new Map();
  const dirty = new Set();
  let latest = {};
  let stopped = false;
  let greeted = false;
  let proven = false;
  let strikes = 0;
  let pingN = 0;
  let awaiting = null;
  let missed = 0;
  let pingTimer = null;
  let flushTimer = null;
  let loadTimer = setTimer(() => stop('load'), BUDGET.loadMs);

  function post(message) {
    if (stopped) return;
    try {
      port.postMessage({ v: API, ...message });
    } catch {
      stop('protocol');
    }
  }

  function stop(reason) {
    if (stopped) return;
    stopped = true;
    clearTimer(loadTimer);
    clearTimer(pingTimer);
    clearTimer(flushTimer);
    onStop(reason);
  }

  function strike() {
    strikes += 1;
    if (strikes >= BUDGET.strikes) stop('protocol');
  }

  function ping() {
    if (stopped) return;
    if (!attached()) {
      awaiting = null;
      missed = 0;
      pingTimer = setTimer(ping, BUDGET.pingMs);
      return;
    }
    if (awaiting !== null) {
      missed += 1;
      if (missed >= BUDGET.missedPings) {
        stop('unresponsive');
        return;
      }
    }
    pingN += 1;
    awaiting = pingN;
    post({ type: 'ping', n: pingN });
    pingTimer = setTimer(ping, BUDGET.pingMs);
  }

  const stateOf = (name) => slotState(slots[name], latest?.[slots[name]?.entity]);

  function flush() {
    flushTimer = null;
    for (const name of dirty) {
      const state = stateOf(name);
      const text = JSON.stringify(state);
      if (sent.get(name) === text) continue;
      sent.set(name, text);
      post({ type: 'state', slot: name, state });
    }
    dirty.clear();
  }

  function hello(message) {
    if (greeted) return strike();
    if (message.api !== API || message.api !== placement.api) return stop('protocol');
    greeted = true;
    clearTimer(loadTimer);
    const entities = {};
    for (const name of Object.keys(slots)) {
      entities[name] = stateOf(name);
      sent.set(name, JSON.stringify(entities[name]));
    }
    const { size = 'm', locale = 'en', theme = {} } = context();
    post({ type: 'init', api: API, tile: { id: placement.tile, version: placement.version ?? '' }, size, locale, theme, entities });
    pingTimer = setTimer(ping, BUDGET.pingMs);
    return undefined;
  }

  function call(message) {
    if (!calls.take()) {
      post({ type: 'result', id: message.id, ok: false, code: 'rate_limited' });
      return;
    }
    const [domain, service] = message.action.split('.');
    let result;
    try {
      result = callService(domain, service, {
        target: { entity_id: message.entity }, serviceData: message.data, customTile: placement.id,
      });
    } catch (error) {
      result = Promise.reject(error);
    }
    Promise.resolve(result).then(
      () => post({ type: 'result', id: message.id, ok: true }),
      (error) => post({
        type: 'result', id: message.id, ok: false,
        code: typeof error?.code === 'string' ? error.code.slice(0, 40) : 'failed',
        error: typeof error?.message === 'string' ? error.message.slice(0, 200) : 'failed',
      }),
    );
  }

  return {
    /** A message the tile posted down its port. */
    receive(raw) {
      if (stopped) return;
      if (!messages.take()) return stop('flood');
      const checked = checkMessage(raw, placement);
      if (!checked.ok) {
        if (checked.why === 'not_allowed' && greeted) {
          post({ type: 'result', id: checked.id, ok: false, code: 'not_allowed' });
        } else strike();
        return undefined;
      }
      const { message } = checked;
      if (message.type === 'stop') return stop(message.reason);
      if (message.type === 'hello') return hello(message);
      // Nothing but a hello before the hello.
      if (!greeted) return strike();
      if (message.type === 'pong') {
        if (message.n !== awaiting) return strike();
        awaiting = null;
        missed = 0;
        if (!proven) {
          proven = true;
          onProven();
        }
        return undefined;
      }
      return call(message);
    },
    /** The board's states changed: the tile hears of its own entities, no faster than the budget. */
    states(states) {
      latest = states ?? {};
      if (stopped || !greeted) return;
      for (const name of Object.keys(slots)) dirty.add(name);
      flushTimer ??= setTimer(flush, BUDGET.stateMs);
    },
    /** The tile's size or the theme changed. */
    context() {
      if (!greeted) return;
      const { size = 'm', theme = {} } = context();
      post({ type: 'context', size, theme });
    },
    stop,
    /** Let go without a verdict: the frame left with the board, or loaded again. */
    close() {
      stopped = true;
      clearTimer(loadTimer);
      clearTimer(pingTimer);
      clearTimer(flushTimer);
    },
    get stopped() {
      return stopped;
    },
  };
}
