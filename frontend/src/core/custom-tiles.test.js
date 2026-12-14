import { describe, expect, it, vi } from 'vitest';

import { applyArrange, tileKeys } from './arrange.js';
import { API, BUDGET, REASONS, checkMessage, crashGuard, createBridge, createBudget, isAndroidWebView, isWebKit, messageFrom, slotState, tilesOffHere, withCustomTiles } from './custom-tiles.js';
import { tileAllowed, setFeaturesOff } from './features.js';

/* Custom tiles (#42, docs/CUSTOM-TILES.md). The tile's code is hostile in
 * every test here: what is checked is what the board does whatever arrives. */

const placement = (changes = {}) => ({
  id: 't1', tile: 'desk-lamp', hash: 'a'.repeat(64), label: 'Lamp', runs: true, api: 2, version: '1.2.0',
  slots: {
    lamp: { entity: 'light.desk', attributes: ['brightness'], actions: { 'light.toggle': {}, 'light.turn_on': { brightness_pct: 'number' } } },
    reading: { entity: 'sensor.desk_temperature', attributes: [], actions: {} },
  },
  ...changes,
});

const STATES = {
  'light.desk': { state: 'on', last_changed: '2026-01-01T00:00:00Z', attributes: { friendly_name: 'Desk', brightness: 128, rgb_color: [1, 2, 3], secret: 'x' } },
  'sensor.desk_temperature': { state: '21.5', attributes: { friendly_name: 'Desk temperature', unit_of_measurement: '°C' } },
  'lock.front_door': { state: 'locked', attributes: { code: '1234' } },
};

/** A bridge on a fake clock, with what it posted and what it called. */
function rig(changes = {}) {
  let now = 0;
  const timers = new Map();
  let nextTimer = 1;
  const posted = [];
  const calls = [];
  const stops = [];
  let answer = () => Promise.resolve();
  const bridge = createBridge({
    placement: placement(changes.placement),
    port: { postMessage: (message) => posted.push(message) },
    callService: (domain, service, options) => {
      calls.push({ domain, service, options });
      return answer(domain, service, options);
    },
    onStop: (reason) => stops.push(reason),
    onProven: changes.onProven,
    attached: changes.attached,
    context: () => ({ size: 's', locale: 'en', theme: { text: 'white' } }),
    now: () => now,
    setTimer: (fn, ms) => {
      const id = nextTimer;
      nextTimer += 1;
      timers.set(id, { fn, at: now + ms });
      return id;
    },
    clearTimer: (id) => timers.delete(id),
  });
  const advance = (ms) => {
    const until = now + ms;
    for (;;) {
      const due = [...timers.entries()].filter(([, timer]) => timer.at <= until).sort((a, b) => a[1].at - b[1].at)[0];
      if (!due) break;
      timers.delete(due[0]);
      now = due[1].at;
      due[1].fn();
    }
    now = until;
  };
  const hello = () => bridge.receive({ v: API, type: 'hello', api: API });
  const of = (type) => posted.filter((message) => message.type === type);
  return { bridge, posted, calls, stops, advance, hello, of, setAnswer: (fn) => { answer = fn; } };
}

const flush = () => new Promise((resolve) => { setTimeout(resolve, 0); });

describe('custom tiles: on the board', () => {
  it('joins the room’s tiles, keyed by placement, and is arranged like any tile', () => {
    const config = { tiles: [{ kind: 'light', label: 'Lights', entity: 'light.a' }] };
    const out = withCustomTiles(config, [placement(), placement({ id: 't2', label: 'Lamp' })]);
    expect(out.tiles.map((tile) => tile.kind)).toEqual(['light', 'custom', 'custom']);
    // Two tiles with the same label are still two keys: the key is the placement.
    expect(tileKeys(out.tiles)).toEqual(['light', 'custom:t1', 'custom:t2']);
    const arranged = applyArrange(out.tiles, { order: ['custom:t2', 'light'], tiles: { 'custom:t1': { hidden: true }, 'custom:t2': { size: 'l' } } });
    expect(arranged.map((tile) => tile.key)).toEqual(['custom:t2', 'light']);
    expect(arranged[0].size).toBe('l');
    expect(arranged[0].placement.id).toBe('t2');
  });

  it('hands back the very same config when the board has none', () => {
    const config = { tiles: [] };
    expect(withCustomTiles(config, null)).toBe(config);
    expect(withCustomTiles(config, [])).toBe(config);
    expect(withCustomTiles(config, [null, 'x', {}])).toBe(config);
  });

  it('is not drawn while the feature is off', () => {
    setFeaturesOff(['custom_tiles']);
    expect(tileAllowed({ kind: 'custom' })).toBe(false);
    setFeaturesOff([]);
    expect(tileAllowed({ kind: 'custom' })).toBe(true);
    setFeaturesOff(null);
  });
});

describe('custom tiles: what a tile is shown', () => {
  it('is the state, name and unit, and only the attributes its manifest named', () => {
    const shown = slotState(placement().slots.lamp, STATES['light.desk']);
    expect(shown).toEqual({ domain: 'light', state: 'on', name: 'Desk', unit: '', changed: '2026-01-01T00:00:00Z', attributes: { brightness: 128 } });
    expect(JSON.stringify(shown)).not.toContain('light.desk');
    expect(slotState(placement().slots.reading, STATES['sensor.desk_temperature']).unit).toBe('°C');
    expect(slotState(placement().slots.lamp, undefined)).toBeNull();
  });

  it('never passes on a prototype’s property or something that is not plain data', () => {
    const spec = { entity: 'sensor.x', attributes: ['constructor', '__proto__', 'deep', 'fn'] };
    const deep = { a: { b: { c: { d: { e: 1 } } } } };
    const shown = slotState(spec, { state: 1, attributes: { deep, fn: () => 1 } });
    expect(Object.keys(shown.attributes).sort()).toEqual(['deep', 'fn']);
    expect(shown.attributes.fn).toBeNull();
    expect(JSON.stringify(shown.attributes.deep)).not.toContain('"e"');
    expect(() => structuredClone(shown)).not.toThrow();
  });
});

describe('custom tiles: checking a message', () => {
  const check = (message) => checkMessage(message, placement());

  it('accepts the three messages of the protocol, with only their own fields', () => {
    expect(check({ v: 2, type: 'hello', api: 2, extra: 'x' })).toEqual({ ok: true, message: { type: 'hello', api: 2 } });
    expect(check({ v: 2, type: 'pong', n: 3 })).toEqual({ ok: true, message: { type: 'pong', n: 3 } });
    expect(check({ v: 2, type: 'call', id: 7, slot: 'lamp', action: 'light.turn_on', data: { brightness_pct: 40 }, entity: 'lock.front_door', target: { entity_id: 'lock.front_door' } }))
      .toEqual({ ok: true, message: { type: 'call', id: 7, slot: 'lamp', action: 'light.turn_on', data: { brightness_pct: 40 }, entity: 'light.desk' } });
  });

  it.each([
    null, undefined, 'hello', 42, [], [{ v: 2, type: 'hello', api: 2 }],
    {}, { type: 'hello', api: 2 }, { v: 1, type: 'hello', api: 2 }, { v: '2', type: 'hello', api: 2 },
    { v: 2, type: 'hello' }, { v: 2, type: 'hello', api: '2' },
    { v: 2, type: 'pong' }, { v: 2, type: 'pong', n: 1.5 },
    { v: 2, type: 'state', slot: 'lamp' }, { v: 2, type: 'init' }, { v: 2, type: 'eval', code: 'x' }, { v: 2, type: 'constructor' },
    { v: 2, type: 'call', slot: 'lamp', action: 'light.toggle' },
    { v: 2, type: 'call', id: 0, slot: 'lamp', action: 'light.toggle' },
    { v: 2, type: 'call', id: 1.5, slot: 'lamp', action: 'light.toggle' },
    { v: 2, type: 'call', id: 1, slot: 'LAMP', action: 'light.toggle' },
    { v: 2, type: 'call', id: 1, slot: 'lamp', action: 'light.toggle; lock.unlock' },
    { v: 2, type: 'call', id: 1, slot: ['lamp'], action: 'light.toggle' },
  ])('is not the protocol: %j', (message) => {
    expect(check(message)).toEqual({ ok: false, why: 'protocol' });
  });

  it.each([
    ['a slot it was not given', { slot: 'lock', action: 'lock.unlock' }],
    ['a slot named like a prototype property', { slot: 'constructor', action: 'light.toggle' }],
    ['an action nobody approved', { slot: 'lamp', action: 'light.turn_off' }],
    ['an action named like a prototype property', { slot: 'lamp', action: 'to.string' }],
    ['an entity it only reads', { slot: 'reading', action: 'light.toggle' }],
    ['a second entity in the data', { slot: 'lamp', action: 'light.turn_on', data: { entity_id: 'lock.front_door' } }],
    ['data the action does not take', { slot: 'lamp', action: 'light.toggle', data: { brightness_pct: 40 } }],
    ['a value of the wrong kind', { slot: 'lamp', action: 'light.turn_on', data: { brightness_pct: '40' } }],
    ['an object where a number goes', { slot: 'lamp', action: 'light.turn_on', data: { brightness_pct: { entity_id: 'lock.front_door' } } }],
    ['a number that is not one', { slot: 'lamp', action: 'light.turn_on', data: { brightness_pct: Infinity } }],
    ['data that is a list', { slot: 'lamp', action: 'light.turn_on', data: [1] }],
  ])('is refused, and answered: %s', (_name, fields) => {
    expect(check({ v: 2, type: 'call', id: 5, ...fields })).toEqual({ ok: false, why: 'not_allowed', id: 5 });
  });

  it('holds strings to the action’s kind and length', () => {
    const select = placement({ slots: { mode: { entity: 'input_select.mode', attributes: [], actions: { 'input_select.select_option': { option: 'string' } } } } });
    const call = (option) => checkMessage({ v: 2, type: 'call', id: 1, slot: 'mode', action: 'input_select.select_option', data: { option } }, select);
    expect(call('Away').ok).toBe(true);
    expect(call('').ok).toBe(false);
    expect(call('x'.repeat(65)).ok).toBe(false);
    expect(call(5).ok).toBe(false);
  });
});

describe('custom tiles: who a window message is from', () => {
  // Windows as the board sees another origin's: only `parent` is readable.
  const board = {};
  board.parent = board;
  const relay = { parent: board };
  const tile = { parent: relay };
  const nested = { parent: tile };
  const otherRelay = { parent: board };
  const otherTile = { parent: otherRelay };

  it('tells the relay from the tile inside it and from everyone else', () => {
    expect(messageFrom(relay, relay)).toBe('relay');
    expect(messageFrom(tile, relay)).toBe('inside');
    expect(messageFrom(nested, relay)).toBe('inside');
    expect(messageFrom(otherRelay, relay)).toBeNull();
    expect(messageFrom(otherTile, relay)).toBeNull();
    expect(messageFrom(board, relay)).toBeNull();
    expect(messageFrom(null, relay)).toBeNull();
    expect(messageFrom(tile, null)).toBeNull();
  });

  it('gives up on a window that is gone or throws, and on a chain with no end', () => {
    const gone = { get parent() { throw new Error('detached'); } };
    expect(messageFrom(gone, relay)).toBeNull();
    const a = {};
    const b = { parent: a };
    a.parent = b;
    expect(messageFrom(a, relay)).toBeNull();
    expect(messageFrom({ parent: null }, relay)).toBeNull();
  });
});

describe('custom tiles: the budget', () => {
  it('lets a number through per window and no more', () => {
    let now = 0;
    const budget = createBudget(3, 1000, () => now);
    expect([budget.take(), budget.take(), budget.take(), budget.take()]).toEqual([true, true, true, false]);
    now = 999;
    expect(budget.take()).toBe(false);
    now = 1000;
    expect(budget.take()).toBe(true);
  });

  it('names every reason the server accepts', () => {
    expect(REASONS).toEqual(['load', 'unresponsive', 'flood', 'protocol', 'navigation', 'crash']);
  });
});

describe('custom tiles: the bridge', () => {
  it('answers a hello with only the tile’s own entities', () => {
    const { bridge, hello, of, stops } = rig();
    bridge.states(STATES);
    hello();
    const [init] = of('init');
    expect(init.v).toBe(API);
    expect(init.tile).toEqual({ id: 'desk-lamp', version: '1.2.0' });
    expect(init.size).toBe('s');
    expect(Object.keys(init.entities).sort()).toEqual(['lamp', 'reading']);
    expect(init.entities.lamp.attributes).toEqual({ brightness: 128 });
    const text = JSON.stringify(init);
    for (const secret of ['lock', '1234', 'light.desk', 'sensor.desk_temperature', 'rgb_color', 'secret']) expect(text).not.toContain(secret);
    expect(stops).toEqual([]);
  });

  it('stops a tile that does not start within the load budget', () => {
    const { advance, stops, posted } = rig();
    advance(BUDGET.loadMs - 1);
    expect(stops).toEqual([]);
    advance(1);
    expect(stops).toEqual(['load']);
    expect(posted).toEqual([]);
  });

  it('stops a tile written for another API, and tells it nothing', () => {
    const { bridge, stops, posted } = rig();
    bridge.receive({ v: API, type: 'hello', api: 1 });
    expect(stops).toEqual(['protocol']);
    expect(posted).toEqual([]);
    const other = rig({ placement: { api: 1 } });
    other.hello();
    expect(other.stops).toEqual(['protocol']);
  });

  it('ends at once when the frame says it terminated the tile’s worker, for the reason it gives', () => {
    for (const reason of ['unresponsive', 'flood', 'protocol', 'load']) {
      const { bridge, hello, stops } = rig();
      if (reason !== 'load') hello();
      bridge.receive({ v: API, type: 'stop', reason });
      expect(stops).toEqual([reason]);
    }
    // Not a reason the frame has: not the protocol, and nothing a tile can pick to hide behind.
    const { bridge, hello, stops } = rig();
    hello();
    for (const reason of ['navigation', 'crash', 'fine', undefined]) bridge.receive({ v: API, type: 'stop', reason });
    expect(stops).toEqual(['protocol']);
  });

  it('tells a tile nothing before its hello, and counts what it sends as strikes', () => {
    const { bridge, stops, posted, calls } = rig();
    bridge.states(STATES);
    bridge.receive({ v: API, type: 'call', id: 1, slot: 'lamp', action: 'light.toggle' });
    bridge.receive({ v: API, type: 'pong', n: 1 });
    expect(stops).toEqual([]);
    bridge.receive({ v: API, type: 'call', id: 2, slot: 'lock', action: 'lock.unlock' });
    expect(stops).toEqual(['protocol']);
    expect(posted).toEqual([]);
    expect(calls).toEqual([]);
  });

  it('pings, and stops a tile that misses two in a row', () => {
    const proven = vi.fn();
    const { bridge, hello, advance, of, stops } = rig({ onProven: proven });
    hello();
    advance(BUDGET.pingMs);
    expect(of('ping')).toEqual([{ v: API, type: 'ping', n: 1 }]);
    bridge.receive({ v: API, type: 'pong', n: 1 });
    expect(proven).toHaveBeenCalledTimes(1);
    advance(BUDGET.pingMs);
    advance(BUDGET.pingMs);
    expect(stops).toEqual([]);
    advance(BUDGET.pingMs);
    expect(stops).toEqual(['unresponsive']);
    // Stopped is stopped: nothing more is sent or acted on.
    const sentBefore = of('ping').length;
    advance(BUDGET.pingMs * 4);
    expect(of('ping').length).toBe(sentBefore);
  });

  it('does not count a missing answer while the frame is off the glass', () => {
    let on = true;
    const { hello, advance, stops } = rig({ attached: () => on });
    hello();
    advance(BUDGET.pingMs);
    on = false;
    advance(BUDGET.pingMs * 10);
    expect(stops).toEqual([]);
    on = true;
    advance(BUDGET.pingMs * 3);
    expect(stops).toEqual(['unresponsive']);
  });

  it('counts a pong for a ping it never sent as a strike', () => {
    const { bridge, hello, stops } = rig();
    hello();
    for (let n = 0; n < BUDGET.strikes; n += 1) bridge.receive({ v: API, type: 'pong', n: 99 });
    expect(stops).toEqual(['protocol']);
  });

  it('stops a tile after three messages that are not the protocol, and a second hello is one', () => {
    const { bridge, hello, stops } = rig();
    hello();
    hello();
    bridge.receive('garbage');
    expect(stops).toEqual([]);
    bridge.receive({ v: API, type: 'eval', code: 'alert(1)' });
    expect(stops).toEqual(['protocol']);
  });

  it('stops a tile that floods, whatever the messages are', () => {
    const { bridge, hello, advance, stops, calls } = rig();
    hello();
    advance(BUDGET.pingMs);
    for (let n = 0; n < BUDGET.messages + 5 && !stops.length; n += 1) {
      bridge.receive({ v: API, type: 'call', id: n + 1, slot: 'lamp', action: 'light.toggle' });
    }
    expect(stops).toEqual(['flood']);
    // And of those, no more than the call budget reached the house.
    expect(calls.length).toBe(BUDGET.calls);
  });

  it('makes an approved call on the entity the admin bound, marked as the tile’s', async () => {
    const { bridge, hello, calls, of } = rig();
    hello();
    bridge.receive({ v: API, type: 'call', id: 4, slot: 'lamp', action: 'light.turn_on', data: { brightness_pct: 40 }, entity: 'lock.front_door' });
    expect(calls).toEqual([{ domain: 'light', service: 'turn_on', options: { target: { entity_id: 'light.desk' }, serviceData: { brightness_pct: 40 }, customTile: 't1' } }]);
    await flush();
    expect(of('result')).toEqual([{ v: API, type: 'result', id: 4, ok: true }]);
  });

  it('answers a call outside the grant with a refusal and never makes it', async () => {
    const { bridge, hello, calls, of, stops } = rig();
    hello();
    bridge.receive({ v: API, type: 'call', id: 1, slot: 'lock', action: 'lock.unlock' });
    bridge.receive({ v: API, type: 'call', id: 2, slot: 'lamp', action: 'light.turn_off' });
    bridge.receive({ v: API, type: 'call', id: 3, slot: 'lamp', action: 'light.turn_on', data: { entity_id: 'lock.front_door' } });
    await flush();
    expect(calls).toEqual([]);
    expect(of('result').map((r) => [r.id, r.ok, r.code])).toEqual([[1, false, 'not_allowed'], [2, false, 'not_allowed'], [3, false, 'not_allowed']]);
    expect(stops).toEqual([]);
  });

  it('passes the server’s refusal on as a code and a short line, nothing more', async () => {
    const { bridge, hello, of, setAnswer } = rig();
    hello();
    setAnswer(() => Promise.reject(Object.assign(new Error('Ask an adult'), { code: 'not_permitted', stack: 'secret', reason: { deep: true } })));
    bridge.receive({ v: API, type: 'call', id: 9, slot: 'lamp', action: 'light.toggle' });
    await flush();
    expect(of('result')).toEqual([{ v: API, type: 'result', id: 9, ok: false, code: 'not_permitted', error: 'Ask an adult' }]);
  });

  it('refuses calls past the call budget and tells the tile, without stopping it', async () => {
    const { bridge, hello, calls, of, stops } = rig();
    hello();
    for (let n = 1; n <= BUDGET.calls + 2; n += 1) bridge.receive({ v: API, type: 'call', id: n, slot: 'lamp', action: 'light.toggle' });
    await flush();
    expect(calls.length).toBe(BUDGET.calls);
    expect(of('result').filter((r) => r.code === 'rate_limited').map((r) => r.id)).toEqual([BUDGET.calls + 1, BUDGET.calls + 2]);
    expect(stops).toEqual([]);
  });

  it('sends a state only when the tile’s own entity changed, and no faster than the budget', () => {
    const { bridge, hello, advance, of } = rig();
    bridge.states(STATES);
    hello();
    // The same states again, and a change to an entity that is not the tile’s: nothing.
    bridge.states({ ...STATES, 'lock.front_door': { state: 'unlocked', attributes: {} } });
    advance(BUDGET.stateMs);
    expect(of('state')).toEqual([]);
    // An attribute the manifest did not name changes: nothing.
    bridge.states({ ...STATES, 'light.desk': { ...STATES['light.desk'], attributes: { ...STATES['light.desk'].attributes, secret: 'y' } } });
    advance(BUDGET.stateMs);
    expect(of('state')).toEqual([]);
    // Ten changes in one window: one message, the latest.
    for (let n = 0; n < 10; n += 1) bridge.states({ ...STATES, 'sensor.desk_temperature': { state: String(n), attributes: {} } });
    advance(BUDGET.stateMs);
    expect(of('state').map((m) => [m.slot, m.state.state])).toEqual([['reading', '9']]);
  });

  it('lets go without a verdict when the board leaves', () => {
    const { bridge, hello, advance, stops, posted } = rig();
    hello();
    bridge.close();
    const count = posted.length;
    advance(BUDGET.pingMs * 5);
    bridge.receive({ v: API, type: 'call', id: 1, slot: 'lamp', action: 'light.toggle' });
    expect(stops).toEqual([]);
    expect(posted.length).toBe(count);
  });
});

describe('custom tiles: a tile that froze the page', () => {
  function storage() {
    const kept = new Map();
    return { getItem: (key) => (kept.has(key) ? kept.get(key) : null), setItem: (key, value) => kept.set(key, String(value)), removeItem: (key) => kept.delete(key), kept };
  }

  it('says nothing for a tile that proved itself or left with the page', () => {
    const store = storage();
    const guard = crashGuard(placement(), store);
    expect(guard.verdict()).toBeNull();
    guard.loading();
    guard.proven();
    expect(crashGuard(placement(), store).verdict()).toBeNull();
  });

  it('keeps a tile off after the page died with it unproven, then lets it try again', () => {
    let now = 1000;
    const store = storage();
    crashGuard(placement(), store, () => now).loading();
    // The next page load: the mark is still there.
    expect(crashGuard(placement(), store, () => now).verdict()).toBe('crash');
    expect(crashGuard(placement(), store, () => now).verdict()).toBe('off');
    // Another version of the tile is another tile.
    expect(crashGuard(placement({ hash: 'b'.repeat(64) }), store, () => now).verdict()).toBeNull();
    now += BUDGET.offMs;
    expect(crashGuard(placement(), store, () => now).verdict()).toBeNull();
  });

  it('keeps a tile off when the page died twice with it running, not once', () => {
    let now = 1000;
    const store = storage();
    const load = () => {
      const guard = crashGuard(placement(), store, () => now);
      const verdict = guard.verdict();
      if (!verdict) { guard.loading(); guard.proven(); guard.running(); }
      return { guard, verdict };
    };
    // A page that leaves normally leaves no mark, however often.
    load().guard.left();
    expect(load().verdict).toBeNull();
    // The page died with the tile running (it took memory until the browser ended the page): once is not held against it.
    now += 5000;
    expect(load().verdict).toBeNull();
    // It died again within the window: off, and the admin is told.
    now += 5000;
    expect(load().verdict).toBe('crash');
    expect(load().verdict).toBe('off');
    now += BUDGET.offMs;
    expect(load().verdict).toBeNull();
    // Two deaths far apart (a power cut this week, another next week) are not a pattern.
    now += BUDGET.diedWindowMs + 1;
    expect(load().verdict).toBeNull();
    now += BUDGET.diedWindowMs + 1;
    expect(load().verdict).toBeNull();
  });

  it('works without storage: the watchdog is still there', () => {
    const broken = { getItem: () => { throw new Error('denied'); }, setItem: () => { throw new Error('denied'); }, removeItem: () => { throw new Error('denied'); } };
    const guard = crashGuard(placement(), broken);
    expect(guard.verdict()).toBeNull();
    expect(() => { guard.loading(); guard.proven(); guard.keepOff(); guard.running(); guard.left(); }).not.toThrow();
    expect(crashGuard(placement(), null).verdict()).toBeNull();
  });
});

describe('isWebKit: no tile runs in WebKit yet', () => {
  const as = (userAgent, extra = {}) => ({ navigator: { userAgent }, ...extra });
  it('is WebKit for Safari, an iPad, Chrome and Firefox on iOS, and an iPad asking for the desktop site', () => {
    for (const ua of [
      'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15',
      'Mozilla/5.0 (iPad; CPU OS 12_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/12.1 Mobile/15E148 Safari/604.1',
      'Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/123.0 Mobile/15E148 Safari/604.1',
      'Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) FxiOS/124.0 Mobile/15E148 Safari/605.1.15',
      'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15',
    ]) expect(isWebKit(as(ua)), ua).toBe(true);
    expect(isWebKit(as('Mozilla/5.0 (Windows NT 10.0) Chrome/120.0', { GestureEvent: function GestureEvent() {} }))).toBe(true);
  });
  it('is not WebKit for Chromium, its web views, Edge and Firefox', () => {
    for (const ua of [
      'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
      'Mozilla/5.0 (Linux; Android 12; SM-T500 Build/SP1A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/120.0.6099.230 Safari/537.36',
      'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36 Edg/120.0',
      'Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0',
    ]) expect(isWebKit(as(ua)), ua).toBe(false);
  });
});

describe('isAndroidWebView: no tile runs in Android\'s WebView yet', () => {
  const as = (userAgent) => ({ navigator: { userAgent } });
  const WEBVIEW = 'Mozilla/5.0 (Linux; Android 14; sdk_gphone64_x86_64 Build/UE1A.230829.050; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/113.0.5672.136 Safari/537.36';
  it('is the WebView for the tablet app and an old WebView that does not say wv', () => {
    for (const ua of [
      WEBVIEW,
      'Mozilla/5.0 (Linux; Android 12; SM-T500 Build/SP1A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/120.0.6099.230 Safari/537.36',
      'Mozilla/5.0 (Linux; Android 4.4.2; Nexus 7 Build/KOT49H) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/30.0.0.0 Safari/537.36',
    ]) {
      expect(isAndroidWebView(as(ua)), ua).toBe(true);
      expect(tilesOffHere(as(ua)), ua).toBe(true);
    }
  });
  it('is not Chrome on Android, a desktop Chromium or Firefox, where tiles run', () => {
    for (const ua of [
      'Mozilla/5.0 (Linux; Android 14; Pixel Tablet) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
      'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
      'Mozilla/5.0 (Android 14; Mobile; rv:133.0) Gecko/133.0 Firefox/133.0',
    ]) {
      expect(isAndroidWebView(as(ua)), ua).toBe(false);
      expect(tilesOffHere(as(ua)), ua).toBe(false);
    }
  });
});
