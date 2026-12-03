import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ConnectionState, PanelConnection } from './connection.js';

/**
 * A WebSocket double. Real enough to exercise readyState transitions, which is
 * where most of this module's behavior actually lives.
 */
class FakeSocket {
  static instances = [];

  constructor(url) {
    this.url = url;
    this.readyState = 0; // CONNECTING
    this.sent = [];
    FakeSocket.instances.push(this);
  }

  send(data) {
    const message = JSON.parse(data);
    this.sent.push(message);
    // A live server answers every ping (panel_ws.py). `silent` plays one
    // that has stopped answering.
    if (message.type === 'ping' && !this.silent && this.readyState === 1) {
      this.deliver({ type: 'pong' });
    }
  }

  close() {
    this.readyState = 3;
    this.onclose?.({});
  }

  // --- test helpers ---
  open() {
    this.readyState = 1;
    this.onopen?.({});
  }

  deliver(message) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }

  fail() {
    this.onerror?.(new Error('boom'));
    this.close();
  }

  static latest() {
    return FakeSocket.instances.at(-1);
  }

  static reset() {
    FakeSocket.instances = [];
  }
}

class MemoryStorage {
  constructor() {
    this.map = new Map();
  }

  getItem(key) {
    return this.map.has(key) ? this.map.get(key) : null;
  }

  setItem(key, value) {
    this.map.set(key, String(value));
  }
}

let storage;

beforeEach(() => {
  FakeSocket.reset();
  vi.stubGlobal('WebSocket', FakeSocket);
  FakeSocket.OPEN = 1;
  // The sign-in probe (_probeAuth) never reaches a network from a test.
  vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})));
  storage = new MemoryStorage();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function connected({ pageId = null } = {}) {
  const connection = new PanelConnection({ dashboardId: 'kitchen', pageId, storage });
  connection.connect();
  const socket = FakeSocket.latest();
  socket.open();
  return { connection, socket };
}

const DASHBOARD = { id: 'kitchen', name: 'Kitchen', pages: [] };

// --- the socket -------------------------------------------------------------

describe('connecting', () => {
  it('opens a socket for the requested dashboard', () => {
    connected();
    expect(FakeSocket.latest().url).toContain('dashboard_id=kitchen');
  });

  it('asks to be previewed as a profile only when told to', () => {
    new PanelConnection({ dashboardId: 'kitchen', storage, as: 'kid' }).connect();
    expect(FakeSocket.latest().url).toContain('as=kid');
    new PanelConnection({ dashboardId: 'kitchen', storage }).connect();
    expect(FakeSocket.latest().url).not.toContain('as=');
  });

  it('asks for the draft, and caches nothing, in the board editor\'s preview', () => {
    const connection = new PanelConnection({ dashboardId: 'kitchen', storage, draft: true });
    connection.connect();
    const socket = FakeSocket.latest();
    expect(socket.url).toContain('draft=1');
    socket.open();
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, profile: { id: 'p' } });
    connection.close();
    expect(new PanelConnection({ dashboardId: 'kitchen', storage }).loadCache()).toBe(false);
  });

  it('passes the page through so the subscription is scoped to it', () => {
    connected({ pageId: 'second' });
    expect(FakeSocket.latest().url).toContain('page_id=second');
  });

  it('reports connecting, then connected', () => {
    const seen = [];
    const connection = new PanelConnection({ dashboardId: 'kitchen', storage });
    connection.on('status', ({ state }) => seen.push(state));
    connection.connect();
    FakeSocket.latest().open();
    expect(seen).toEqual([ConnectionState.CONNECTING, ConnectionState.CONNECTED]);
  });

  it('does not re-emit an unchanged state', () => {
    const seen = [];
    const { connection } = connected();
    connection.on('status', ({ state }) => seen.push(state));
    connection._setState(ConnectionState.CONNECTED);
    expect(seen).toEqual([]);
  });
});

describe('reconnecting', () => {
  it('retries after a drop', () => {
    vi.useFakeTimers();
    const { socket } = connected();
    socket.close();
    vi.advanceTimersByTime(10_000);
    expect(FakeSocket.instances.length).toBeGreaterThan(1);
  });

  it('backs off rather than hammering', () => {
    vi.useFakeTimers();
    const { socket } = connected();
    socket.close();
    const first = FakeSocket.instances.length;
    // Well short of the second attempt's delay.
    vi.advanceTimersByTime(50);
    expect(FakeSocket.instances.length).toBe(first);
  });

  it('is back within 5 s of the server coming back, however long it was gone (ERR-4)', () => {
    vi.useFakeTimers();
    const { socket } = connected();
    socket.close();
    // Thirty minutes of refused attempts...
    for (let t = 0; t < 30 * 60_000; t += 1000) {
      vi.advanceTimersByTime(1000);
      const s = FakeSocket.latest();
      if (s.readyState !== 3 && s !== socket && !s.__refused) {
        s.__refused = true;
        s.close();
      }
    }
    // ...then the server answers: the next attempt comes within 5 s.
    const before = FakeSocket.instances.length;
    vi.advanceTimersByTime(5000);
    expect(FakeSocket.instances.length).toBeGreaterThan(before);
  });

  it('a server that accepts and then fails is not retried at the first delay for ever', () => {
    vi.useFakeTimers();
    const { socket } = connected();
    socket.close();
    // Each attempt opens and is closed before hello (a 1011 after accept).
    for (let t = 0; t < 20_000; t += 50) {
      vi.advanceTimersByTime(50);
      const s = FakeSocket.latest();
      if (s !== socket && s.readyState === 0) { s.open(); s.close(); }
    }
    // Backed off to the ceiling (~3.5 s): a handful of attempts, not forty.
    expect(FakeSocket.instances.length).toBeLessThan(12);
  });

  it('asks about the sign-in when sockets are refused before they open, and says so', async () => {
    vi.useFakeTimers();
    const fetchSpy = vi.fn(async () => ({ type: 'opaqueredirect', status: 0 }));
    vi.stubGlobal('fetch', fetchSpy);
    const connection = new PanelConnection({ dashboardId: 'kitchen', storage });
    const auth = [];
    connection.on('auth', (e) => auth.push(e));
    connection.connect();
    FakeSocket.latest().close();
    expect(fetchSpy).not.toHaveBeenCalled();
    vi.advanceTimersByTime(5000);
    FakeSocket.latest().close();
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(fetchSpy.mock.calls[0][1]).toMatchObject({ redirect: 'manual' });
    await vi.runAllTicks();
    await Promise.resolve();
    expect(auth).toEqual([{ status: 0, redirect: true }]);
    // At most once every 30 s, however many more are refused.
    vi.advanceTimersByTime(5000);
    FakeSocket.latest().close();
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it('a server that answers the page is not a sign-in problem', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', vi.fn(async () => ({ type: 'basic', status: 200 })));
    const connection = new PanelConnection({ dashboardId: 'kitchen', storage });
    const auth = [];
    connection.on('auth', (e) => auth.push(e));
    connection.connect();
    FakeSocket.latest().close();
    vi.advanceTimersByTime(5000);
    FakeSocket.latest().close();
    await Promise.resolve();
    await Promise.resolve();
    expect(auth).toEqual([]);
  });

  it('stops retrying once closed deliberately', () => {
    vi.useFakeTimers();
    const { connection, socket } = connected();
    connection.close();
    socket.close();
    vi.advanceTimersByTime(60_000);
    expect(FakeSocket.instances.length).toBe(1);
  });

  it('jitters, so a power blip does not have every panel retry in lockstep', () => {
    // Two connections dropping at the same instant must not schedule the same
    // wake-up. Asserted over the delays rather than by mocking Math.random,
    // because the property is "they differ", not "it calls random".
    vi.useFakeTimers();
    const delays = new Set();
    const spy = vi.spyOn(globalThis, 'setTimeout');
    for (let index = 0; index < 6; index += 1) {
      const connection = new PanelConnection({ dashboardId: `p${index}`, storage });
      connection.connect();
      FakeSocket.latest().open();
      spy.mockClear();
      FakeSocket.latest().close();
      const call = spy.mock.calls.find(([, ms]) => typeof ms === 'number' && ms > 0);
      if (call) delays.add(call[1]);
      connection.close();
    }
    expect(delays.size).toBeGreaterThan(1);
    spy.mockRestore();
  });
});

// --- messages ---------------------------------------------------------------

describe('inbound messages', () => {
  it('stores the dashboard and profile from hello', () => {
    const { connection, socket } = connected();
    socket.deliver({
      type: 'hello', dashboard: DASHBOARD, profile: { id: 'p' }, ha_connected: true,
    });
    expect(connection.dashboard.id).toBe('kitchen');
    expect(connection.profile.id).toBe('p');
    expect(connection.haConnected).toBe(true);
  });

  it('replaces the whole state map on a states snapshot', () => {
    const { connection, socket } = connected();
    socket.deliver({ type: 'states', states: { 'light.a': { state: 'on' } } });
    socket.deliver({ type: 'states', states: { 'light.b': { state: 'off' } } });
    expect(Object.keys(connection.states)).toEqual(['light.b']);
  });

  it('merges a state_changed rather than replacing', () => {
    const { connection, socket } = connected();
    socket.deliver({
      type: 'states',
      states: { 'light.a': { state: 'on' }, 'light.b': { state: 'off' } },
    });
    socket.deliver({ type: 'state_changed', states: { 'light.b': { state: 'on' } } });
    expect(connection.states['light.a'].state).toBe('on');
    expect(connection.states['light.b'].state).toBe('on');
  });

  it('turns the compressed stream\'s epoch seconds into ISO times', () => {
    // "Away since Wed" for somebody who left on Thursday (the bedside,
    // 2026-11-26): HA's compressed subscription sends `lc` as epoch seconds,
    // and every reader here did `new Date(value)`, January 1970.
    const { connection, socket } = connected();
    const thursday = Date.UTC(2026, 10, 26, 23, 40, 4) / 1000 + 0.31;
    socket.deliver({ type: 'states', states: { 'person.a': { state: 'not_home', last_changed: thursday, last_updated: thursday } } });
    expect(connection.states['person.a'].last_changed).toBe('2026-11-26T23:40:04.310Z');
    socket.deliver({ type: 'state_changed', states: { 'person.a': { state: 'home', last_changed: thursday + 60 } } });
    expect(connection.states['person.a'].last_changed).toBe('2026-11-26T23:41:04.310Z');
    // An ISO string (the REST path) is left as it came.
    socket.deliver({ type: 'state_changed', states: { 'person.a': { state: 'home', last_changed: '2026-11-26T08:05:00+00:00' } } });
    expect(connection.states['person.a'].last_changed).toBe('2026-11-26T08:05:00+00:00');
  });

  it('removes an entity when its state arrives as null', () => {
    // An entity deleted in HA must actually disappear, or a widget keeps
    // rendering a value that no longer exists anywhere.
    const { connection, socket } = connected();
    socket.deliver({ type: 'states', states: { 'light.a': { state: 'on' } } });
    socket.deliver({ type: 'state_changed', states: { 'light.a': null } });
    expect('light.a' in connection.states).toBe(false);
  });

  it('routes template results to the widget that asked', () => {
    const { connection, socket } = connected();
    const seen = [];
    connection.onTemplateResult('w1', (payload) => seen.push(payload));
    socket.deliver({ type: 'template_result', widget_id: 'w1', result: '42' });
    socket.deliver({ type: 'template_result', widget_id: 'other', result: 'nope' });
    expect(seen).toEqual([{ result: '42', error: undefined }]);
  });

  it('emits anything unrecognised as a directive', () => {
    const { connection, socket } = connected();
    const seen = [];
    connection.on('directive', (message) => seen.push(message.type));
    socket.deliver({ type: 'popup_widget', widget: {} });
    socket.deliver({ type: 'screensaver', state: 'on' });
    expect(seen).toEqual(['popup_widget', 'screensaver']);
  });

  it('measures its clock against the server\'s pong and says so in the next ping', () => {
    const { connection, socket } = connected();
    socket.silent = true;
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, profile: {} });
    expect(socket.sent.at(-1).type).toBe('ping');
    expect(socket.sent.at(-1).clock_skew_s).toBeUndefined();
    // The server's clock is ten minutes behind this device's (a Pi without NTP).
    socket.deliver({ type: 'pong', now: Date.now() / 1000 - 600 });
    expect(Math.round(connection.clockSkewMs / 1000)).toBe(600);
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, profile: {} });
    expect(socket.sent.at(-1).clock_skew_s).toBe(600);
  });

  it('an older server\'s bare pong measures nothing', () => {
    const { connection, socket } = connected();
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, profile: {} });
    expect(connection.clockSkewMs).toBeNull();
  });

  it('ignores a pong', () => {
    const { connection, socket } = connected();
    const seen = [];
    connection.on('directive', (message) => seen.push(message));
    socket.deliver({ type: 'pong' });
    expect(seen).toEqual([]);
  });
});

// --- service calls ----------------------------------------------------------

describe('callService', () => {
  it('sends the call and resolves on the matching result', async () => {
    const { connection, socket } = connected();
    const promise = connection.callService('light', 'turn_on', {
      target: { entity_id: 'light.a' },
    });
    const sent = socket.sent.at(-1);
    expect(sent.domain).toBe('light');
    expect(sent.service).toBe('turn_on');

    socket.deliver({ type: 'result', id: sent.id, success: true });
    await expect(promise).resolves.toMatchObject({ success: true });
  });

  it('rejects with the server-supplied error', async () => {
    const { connection, socket } = connected();
    const promise = connection.callService('light', 'turn_on');
    socket.deliver({
      type: 'result', id: socket.sent.at(-1).id, success: false, error: 'nope',
    });
    await expect(promise).rejects.toThrow('nope');
  });

  it('rejects immediately when offline rather than queueing', async () => {
    // Replaying "turn the lights on" from three minutes ago when the socket
    // returns is worse than not doing it (FR-HA-4).
    const connection = new PanelConnection({ dashboardId: 'kitchen', storage });
    await expect(connection.callService('light', 'turn_on')).rejects.toThrow(/not connected/i);
  });

  it('fails every pending call when the socket drops', async () => {
    const { connection, socket } = connected();
    const promise = connection.callService('light', 'turn_on');
    socket.close();
    await expect(promise).rejects.toThrow();
  });

  it('gives each call a distinct id', () => {
    const { connection, socket } = connected();
    connection.callService('light', 'turn_on').catch(() => {});
    connection.callService('light', 'turn_off').catch(() => {});
    const ids = socket.sent.map((message) => message.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it('carries pin and require_pin only when given (FR-SEC-5)', () => {
    const { connection, socket } = connected();
    connection.callService('light', 'turn_on').catch(() => {});
    expect(socket.sent.at(-1)).not.toHaveProperty('pin');
    expect(socket.sent.at(-1)).not.toHaveProperty('require_pin');

    connection
      .callService('lock', 'unlock', {
        target: { entity_id: 'lock.a' }, pin: '2468', requirePin: true,
      })
      .catch(() => {});
    expect(socket.sent.at(-1)).toMatchObject({
      domain: 'lock', service: 'unlock', target: { entity_id: 'lock.a' },
      pin: '2468', require_pin: true,
    });
  });

  it('says a profile\'s refusal in the screen\'s own words (docs/PERMISSIONS.md)', async () => {
    const { connection, socket } = connected();
    const promise = connection.callService('lock', 'unlock');
    socket.deliver({
      type: 'result', id: socket.sent.at(-1).id, success: false,
      error: 'server words', code: 'not_permitted', reason: 'ask_adult',
    });
    await expect(promise).rejects.toMatchObject({ message: 'Ask an adult', code: 'not_permitted' });
  });

  it('rejects with the server code, so a PIN refusal can be told from any other', async () => {
    const { connection, socket } = connected();
    const promise = connection.callService('lock', 'unlock');
    socket.deliver({
      type: 'result', id: socket.sent.at(-1).id, success: false,
      error: 'This action requires a PIN', code: 'pin_required',
    });
    await expect(promise).rejects.toMatchObject({
      message: 'This action requires a PIN', code: 'pin_required',
    });
  });
});

// --- offline cache (NFR-5, FR-R-6) -----------------------------------------

describe('the offline cache', () => {
  it('restores the last dashboard so a panel does not white-screen', () => {
    const { socket } = connected();
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, profile: { id: 'p' } });
    socket.deliver({ type: 'states', states: { 'light.a': { state: 'on' } } });

    const cold = new PanelConnection({ dashboardId: 'kitchen', storage });
    expect(cold.loadCache()).toBe(true);
    expect(cold.dashboard.id).toBe('kitchen');
    expect(cold.states['light.a'].state).toBe('on');
  });

  it('reports no cache on a first ever boot', () => {
    expect(new PanelConnection({ dashboardId: 'kitchen', storage }).loadCache()).toBe(false);
  });

  it('treats a corrupt cache as no cache', () => {
    storage.setItem('hadash:panel:kitchen', '{ not json');
    expect(new PanelConnection({ dashboardId: 'kitchen', storage }).loadCache()).toBe(false);
  });

  it('refuses a cache written by an older format', () => {
    // Restoring a shape this build no longer understands would render a
    // dashboard of undefineds, which looks like data loss rather than a
    // version skew.
    storage.setItem(
      'hadash:panel:kitchen',
      JSON.stringify({ version: -1, dashboard: DASHBOARD }),
    );
    expect(new PanelConnection({ dashboardId: 'kitchen', storage }).loadCache()).toBe(false);
  });

  it('caches per dashboard, not globally', () => {
    const { socket } = connected();
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, profile: null });
    socket.deliver({ type: 'states', states: {} });
    expect(new PanelConnection({ dashboardId: 'bedroom', storage }).loadCache()).toBe(false);
  });

  it('survives storage being full or disabled', () => {
    const hostile = {
      getItem: () => null,
      setItem: () => {
        throw new Error('QuotaExceededError');
      },
    };
    const connection = new PanelConnection({ dashboardId: 'kitchen', storage: hostile });
    connection.connect();
    const socket = FakeSocket.latest();
    socket.open();
    // Must not throw: a panel that cannot cache should still run.
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, profile: null });
    socket.deliver({ type: 'states', states: { 'light.a': { state: 'on' } } });
    expect(connection.states['light.a'].state).toBe('on');
  });

  it('works with no storage at all', () => {
    const connection = new PanelConnection({ dashboardId: 'kitchen', storage: null });
    expect(connection.loadCache()).toBe(false);
    connection.connect();
    FakeSocket.latest().open();
    FakeSocket.latest().deliver({ type: 'states', states: {} });
  });

  it('restores the appearance with the board, so the first paint wears the right clock', () => {
    // The desk cold boot painted the default look and then reflowed when
    // hello landed — the cache already stores night_window for exactly this
    // class of flash, and appearance rides the same envelope.
    const { socket } = connected();
    socket.deliver({
      type: 'hello', dashboard: DASHBOARD, profile: null,
      appearance: { hour12: false, accent: '#abc' },
    });
    socket.deliver({ type: 'states', states: {} });

    const cold = new PanelConnection({ dashboardId: 'kitchen', storage });
    expect(cold.loadCache()).toBe(true);
    expect(cold.appearance).toEqual({ hour12: false, accent: '#abc' });
  });
});

describe('a text-size change before its reload', () => {
  it('goes into the cache the reload boots from, beside the step it does not change', () => {
    const { connection, socket } = connected();
    socket.deliver({
      type: 'hello', dashboard: DASHBOARD, profile: null,
      text_size: { screen: 'standard', person: 'large' },
    });
    connection.rememberTextSize({ screen: 'larger' });
    expect(connection.textSize).toEqual({ screen: 'larger', person: 'large' });

    const cold = new PanelConnection({ dashboardId: 'kitchen', storage });
    expect(cold.loadCache()).toBe(true);
    expect(cold.textSize).toEqual({ screen: 'larger', person: 'large' });
  });

  it('ignores what is not a step object', () => {
    const { connection, socket } = connected();
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, profile: null, text_size: { screen: 'large' } });
    connection.rememberTextSize(null);
    connection.rememberTextSize('larger');
    connection.rememberTextSize(['larger']);
    expect(connection.textSize).toEqual({ screen: 'large' });
  });
});

// --- the debounced cache write ----------------------------------------------

describe('the debounced cache write', () => {
  const KEY = 'hadash.cache.kitchen.all';
  const cachedState = (entityId) => JSON.parse(storage.getItem(KEY)).states[entityId];

  function primed() {
    const { connection, socket } = connected();
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, profile: null });
    socket.deliver({ type: 'states', states: { 'light.a': { state: 'on' } } });
    return { connection, socket };
  }

  it('writes the states snapshot immediately — a reboot must find something', () => {
    vi.useFakeTimers();
    primed();
    // No timer advance: the write that guarantees first paint is not deferred.
    expect(cachedState('light.a').state).toBe('on');
  });

  it('coalesces state_changed churn into one trailing write', () => {
    // The backend flushes every 50ms; writing the whole ~59KB cache from the
    // state_changed handler meant a synchronous stringify-and-store up to
    // twenty times a second, on the thread trying to paint the change.
    vi.useFakeTimers();
    const { socket } = primed();
    const writes = vi.spyOn(storage, 'setItem');

    for (let index = 0; index < 20; index += 1) {
      socket.deliver({ type: 'state_changed', states: { 'light.a': { state: `b${index}` } } });
    }
    expect(writes).not.toHaveBeenCalled();

    vi.advanceTimersByTime(5000);
    expect(writes).toHaveBeenCalledTimes(1);
    // The trailing write carries the *latest* truth, not the first edge's.
    expect(cachedState('light.a').state).toBe('b19');
  });

  it('flushes when the page hides, so a reboot finds a recent board', () => {
    vi.useFakeTimers();
    const { socket } = primed();
    socket.deliver({ type: 'state_changed', states: { 'light.a': { state: 'off' } } });
    expect(cachedState('light.a').state).toBe('on'); // still owed

    window.dispatchEvent(new Event('pagehide'));
    expect(cachedState('light.a').state).toBe('off'); // settled, no timer ran
  });

  it('flushes when the tab goes hidden', () => {
    vi.useFakeTimers();
    const { socket } = primed();
    socket.deliver({ type: 'state_changed', states: { 'light.a': { state: 'off' } } });

    const descriptor = Object.getOwnPropertyDescriptor(document, 'visibilityState');
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => 'hidden',
    });
    try {
      document.dispatchEvent(new Event('visibilitychange'));
    } finally {
      if (descriptor) Object.defineProperty(document, 'visibilityState', descriptor);
      else delete document.visibilityState;
    }
    expect(cachedState('light.a').state).toBe('off');
  });

  it('flushes when the socket drops — the write must not stay owed to a dead connection', () => {
    // The c0540de rule, applied here: the last truth a socket delivered goes
    // to disk with it. A drop is how a power cut announces itself, and the
    // debounce window is exactly when the freshest board would otherwise be
    // lost.
    vi.useFakeTimers();
    const { socket } = primed();
    socket.deliver({ type: 'state_changed', states: { 'light.a': { state: 'off' } } });
    socket.close();
    expect(cachedState('light.a').state).toBe('off');
  });

  it('a stale trailing timer writes the current truth, never a snapshot of the past', () => {
    // A reconnect can land a whole fresh snapshot inside the debounce window;
    // the timer that then fires must not put the old board back.
    vi.useFakeTimers();
    const { socket } = primed();
    socket.deliver({ type: 'state_changed', states: { 'light.a': { state: 'stale' } } });
    socket.deliver({ type: 'states', states: { 'light.a': { state: 'fresh' } } });
    vi.advanceTimersByTime(5000);
    expect(cachedState('light.a').state).toBe('fresh');
  });
});

// --- templates --------------------------------------------------------------

describe('template subscriptions', () => {
  it('subscribes and unsubscribes over the socket', () => {
    const { connection, socket } = connected();
    connection.subscribeTemplate('w1', '{{ 1 + 1 }}');
    expect(socket.sent.at(-1)).toMatchObject({ type: 'subscribe_template', widget_id: 'w1' });
    connection.unsubscribeTemplate('w1');
    expect(socket.sent.at(-1)).toMatchObject({ type: 'unsubscribe_template', widget_id: 'w1' });
  });

  it('does not send while offline', () => {
    const connection = new PanelConnection({ dashboardId: 'kitchen', storage });
    connection.subscribeTemplate('w1', '{{ x }}'); // must not throw
    connection.unsubscribeTemplate('w1');
  });

  it('drops the handler on unsubscribe so a stale widget stops updating', () => {
    const { connection, socket } = connected();
    const seen = [];
    connection.onTemplateResult('w1', (payload) => seen.push(payload));
    connection.unsubscribeTemplate('w1');
    socket.deliver({ type: 'template_result', widget_id: 'w1', result: 'late' });
    expect(seen).toEqual([]);
  });

  it('a subscribe sent before the socket opened is replayed on hello — every cache boot', () => {
    // The widget subscribes exactly once (its own guard eats repeats), and on
    // a cold boot the cache paint renders it before the socket exists. The
    // request used to be dropped silently, so the tile said "Rendering…"
    // forever.
    const connection = new PanelConnection({ dashboardId: 'kitchen', storage });
    connection.subscribeTemplate('w1', '{{ x }}');
    connection.connect();
    const socket = FakeSocket.latest();
    socket.open();
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, profile: null });
    expect(socket.sent).toContainEqual(
      expect.objectContaining({ type: 'subscribe_template', widget_id: 'w1', template: '{{ x }}' }),
    );
  });

  it('a reconnect hello re-subscribes on the fresh socket', () => {
    // The server keeps template subscriptions per socket, so they died with
    // the old one; the widget's own early-return means nothing widget-side
    // ever re-sends. The tile froze on its last value after every reconnect.
    vi.useFakeTimers();
    const { connection, socket } = connected();
    connection.subscribeTemplate('w1', '{{ x }}');
    socket.close();
    vi.advanceTimersByTime(10_000);
    const fresh = FakeSocket.latest();
    expect(fresh).not.toBe(socket);
    fresh.open();
    fresh.deliver({ type: 'hello', dashboard: DASHBOARD, profile: null });
    expect(fresh.sent).toContainEqual(
      expect.objectContaining({ type: 'subscribe_template', widget_id: 'w1' }),
    );
  });

  it('an unsubscribed widget is not replayed', () => {
    const { connection, socket } = connected();
    connection.subscribeTemplate('w1', '{{ x }}');
    connection.unsubscribeTemplate('w1');
    socket.sent.length = 0;
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, profile: null });
    expect(socket.sent.filter((m) => m.type === 'subscribe_template')).toEqual([]);
  });
});

// --- the heartbeat (the shown echo) -----------------------------------------

describe('the heartbeat', () => {
  it('answers hello at once with what the glass is showing', () => {
    // The first echo rides the hello, so a divergence is noticed within one
    // interval of connecting rather than two.
    const { connection, socket } = connected();
    connection.setShownProvider(() => ({ screensaver: 'ambient', dashboard_id: 'kitchen' }));
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, profile: null });
    expect(socket.sent.at(-1)).toEqual({
      type: 'ping',
      // The engine drawing this panel, once per socket (the admin's fleet view).
      ...(navigator.userAgent ? { ua: navigator.userAgent.slice(0, 300) } : {}),
      shown: { screensaver: 'ambient', dashboard_id: 'kitchen' },
    });
  });

  it('keeps beating on an interval, reading the provider at send time', () => {
    // At send time, never captured: a directive the page failed to apply is
    // exactly the divergence the server is listening for.
    vi.useFakeTimers();
    const { connection, socket } = connected();
    let mode = 'night';
    connection.setShownProvider(() => ({ screensaver: mode, dashboard_id: 'kitchen' }));

    vi.advanceTimersByTime(15_000);
    expect(socket.sent.at(-1).shown.screensaver).toBe('night');

    mode = 'ambient';
    vi.advanceTimersByTime(15_000);
    expect(socket.sent.at(-1).shown.screensaver).toBe('ambient');
  });

  it('sends a bare ping when no provider is registered — the field is optional', () => {
    vi.useFakeTimers();
    const { socket } = connected();
    vi.advanceTimersByTime(15_000);
    const ping = socket.sent.at(-1);
    expect(ping.type).toBe('ping');
    expect('shown' in ping).toBe(false);
  });

  it('drops a socket that stops answering, and reconnects', () => {
    vi.useFakeTimers();
    const { connection, socket } = connected();
    const before = FakeSocket.instances.length;
    socket.silent = true;
    vi.advanceTimersByTime(15_000); // ping
    expect(connection.state).toBe(ConnectionState.CONNECTED);
    vi.advanceTimersByTime(4_900);
    expect(connection.state, 'not before the timeout').toBe(ConnectionState.CONNECTED);
    vi.advanceTimersByTime(200);
    expect(connection.state).toBe(ConnectionState.DISCONNECTED);
    vi.advanceTimersByTime(60_000);
    expect(FakeSocket.instances.length, 'a new socket was opened').toBeGreaterThan(before);
  });

  it('any frame counts as an answer', () => {
    vi.useFakeTimers();
    const { connection, socket } = connected();
    socket.silent = true;
    vi.advanceTimersByTime(15_000);
    socket.deliver({ type: 'state_changed', states: {} });
    vi.advanceTimersByTime(5_000);
    expect(connection.state).toBe(ConnectionState.CONNECTED);
  });

  it('stands down with the connection — no beat owed to a dead socket', () => {
    vi.useFakeTimers();
    const { connection, socket } = connected();
    connection.close();
    socket.sent.length = 0;
    vi.advanceTimersByTime(120_000);
    expect(socket.sent).toEqual([]);
  });
});

describe('the house, before anyone has said', () => {
  it('is unknown (null) until a hello', () => {
    const { connection, socket } = connected();
    expect(connection.haConnected).toBeNull();
    socket.deliver({ type: 'hello', dashboard: DASHBOARD, ha_connected: false });
    expect(connection.haConnected).toBe(false);
  });
});

describe('back on screen (a phone out of the pocket)', () => {
  const show = (state) => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state });
    document.dispatchEvent(new Event('visibilitychange'));
  };
  afterEach(() => { delete document.visibilityState; });

  it('asks the server at once instead of waiting for the next heartbeat', () => {
    vi.useFakeTimers();
    const { connection, socket } = connected();
    socket.silent = true;
    const pings = () => socket.sent.filter((m) => m.type === 'ping').length;
    const before = pings();
    show('hidden');
    show('visible');
    expect(pings()).toBe(before + 1);
    expect(connection.visibleSince).not.toBeNull();
    // A dead line is known within the pong wait, not 15 s later.
    vi.advanceTimersByTime(5_100);
    expect(connection.state).not.toBe(ConnectionState.CONNECTED);
    connection.close();
  });

  it('a reconnect waiting out its backoff goes at once', () => {
    vi.useFakeTimers();
    const { connection, socket } = connected();
    socket.close();
    const n = FakeSocket.instances.length;
    show('visible');
    expect(FakeSocket.instances.length).toBeGreaterThan(n);
    connection.close();
  });
});
