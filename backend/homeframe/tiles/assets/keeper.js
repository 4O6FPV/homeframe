/* Homeframe custom tiles: the keeper (docs/CUSTOM-TILES.md, API 2).
 *
 * This is Homeframe's code, not the tile's. It runs in a worker the tile's
 * frame starts (host.js), with the tree's rules (tree.js) before it, and it
 * starts the tile's own worker from the script it is handed. It stands
 * between the two so that whatever a tile does with its thread and its
 * messages lands here, on this thread, and never on a page's:
 *
 * - every message from the tile is counted and checked here. A flood, however
 *   fast, queues up on this thread; the frame and the board hear nothing of it;
 * - a tree that is not a tree (tree.js) is dropped here; the latest good one
 *   goes to the frame, no more often than the budget;
 * - the tile's worker is asked for a beat. One that does not answer (a loop
 *   that never yields), answers late too much of the time (a thread kept
 *   busy: the one sign of a tile's processor time, and of memory it is
 *   filling, that can be seen from outside it), floods, or keeps sending what
 *   is not the protocol is terminated at once, and the frame is told why.
 *
 * A worker has no page: nothing here can be reached by the tile but through
 * the messages it posts. */
(function () {
  'use strict';
  var API = 2;
  var BUDGET = {
    // A beat this often, one at a time. One still unanswered after this long is a
    // loop that never yields: the tile's worker is terminated.
    beatMs: 100,
    deadMs: 3000,
    // The busy budget. How long each beat waited for its answer is how long the
    // tile's thread was busy with something else; an idle tile answers in a
    // millisecond or two (the allowance is for that). More than this much
    // waiting within the window and the tile's worker is terminated.
    busyMs: 2500,
    busyWindowMs: 5000,
    busyAllowanceMs: 10,
    // A tick that comes this late means this thread was kept waiting itself (a
    // device under load, a page that was frozen): nothing is held against the tile for it.
    heldMs: 50,
    // Messages from the tile, of any kind: more than this in the window is a flood.
    messages: 120,
    messagesWindowMs: 10000,
    // Messages that are not the protocol, trees that are not trees: this many and it is stopped.
    strikes: 3,
    // The frame is handed a card at most this often, the latest only.
    renderMs: 100
  };
  var SLOT = /^[a-z][a-z0-9_]{0,31}$/;
  var ACTION = /^[a-z_]{1,40}\.[a-z_]{1,40}$/;
  var KEY = /^[a-z][a-z0-9_]{0,31}$/;

  var scope = self;
  var send = scope.postMessage.bind(scope);
  var Tile = scope.Worker;
  var tile = null;
  var started = false;
  var stopped = false;
  var strikes = 0;
  var stamps = [];
  var beatN = 0;
  var awaiting = null;
  var sentAt = 0;
  var countFrom = 0;
  var ticksWaited = 0;
  var lastTick = 0;
  var greeted = false;
  var waits = [];
  var beatTimer = null;
  var pendingTree = null;
  var renderTimer = null;
  var lastRender = 0;

  function toFrame(message) {
    message.v = API;
    try { send(message); } catch (error) { /* the frame is gone */ }
  }

  function toTile(message) {
    if (stopped || !tile) return;
    message.v = API;
    try { tile.postMessage(message); } catch (error) { /* gone */ }
  }

  function stop(reason) {
    if (stopped) return;
    stopped = true;
    if (tile) { try { tile.terminate(); } catch (error) { /* gone */ } }
    tile = null;
    clearInterval(beatTimer);
    clearTimeout(renderTimer);
    pendingTree = null;
    toFrame({ type: 'stop', reason: reason });
  }

  function strike() {
    strikes += 1;
    if (strikes >= BUDGET.strikes) stop('protocol');
  }

  function overBudget() {
    var now = Date.now();
    while (stamps.length && now - stamps[0] >= BUDGET.messagesWindowMs) stamps.shift();
    if (stamps.length >= BUDGET.messages) return true;
    stamps.push(now);
    return false;
  }

  /**
   * A call for the house: a few fields, each a plain value. `null` when it is
   * not a call at all; `{ refused: id }` when it is one whose data is not
   * plain values (answered, like any call outside the grant).
   */
  function callOf(m) {
    if (typeof m.id !== 'number' || m.id < 1 || m.id > 1e9 || Math.floor(m.id) !== m.id) return null;
    if (typeof m.slot !== 'string' || typeof m.action !== 'string') return null;
    if (!SLOT.test(m.slot) || !ACTION.test(m.action)) return null;
    var refused = { refused: m.id };
    var data = {};
    var raw = m.data;
    if (raw !== undefined && raw !== null) {
      if (typeof raw !== 'object' || Array.isArray(raw)) return refused;
      var proto = Object.getPrototypeOf(raw);
      if (proto !== Object.prototype && proto !== null) return refused;
      var keys = Object.keys(raw);
      if (keys.length > 8) return refused;
      for (var i = 0; i < keys.length; i += 1) {
        var value = raw[keys[i]];
        var kind = typeof value;
        if (!KEY.test(keys[i])) return refused;
        if (kind === 'string' ? value.length > 200 : kind === 'number' ? !isFinite(value) : kind !== 'boolean') return refused;
        data[keys[i]] = value;
      }
    }
    return { type: 'call', id: m.id, slot: m.slot, action: m.action, data: data };
  }

  function flush() {
    renderTimer = null;
    if (stopped || !pendingTree) return;
    var tree = pendingTree;
    pendingTree = null;
    lastRender = Date.now();
    toFrame({ type: 'render', tree: tree });
  }

  /** `ms` more of waiting for the tile's thread; true when that breaks the busy budget. */
  function waited(ms, now) {
    // Counted from the tile's first word: a browser starting a worker is not the tile being busy.
    if (!greeted) return false;
    if (ms > BUDGET.busyAllowanceMs) waits.push([now, ms - BUDGET.busyAllowanceMs]);
    while (waits.length && now - waits[0][0] >= BUDGET.busyWindowMs) waits.shift();
    var sum = 0;
    for (var i = 0; i < waits.length; i += 1) sum += waits[i][1];
    return sum > BUDGET.busyMs;
  }

  function busy() {
    toFrame({ type: 'log', text: 'stopped: the tile kept its thread busy for more than ' + BUDGET.busyMs + ' ms of ' + BUDGET.busyWindowMs });
    stop('unresponsive');
  }

  function fromTile(event) {
    if (stopped) return;
    var m = event.data;
    // The answer to the beat that is out: one per beat, so not part of the tile's own message budget.
    if (m && typeof m === 'object' && m.v === API && m.type === 'beat' && awaiting !== null && m.n === awaiting) {
      var now = Date.now();
      awaiting = null;
      if (waited(now - countFrom, now)) busy();
      return;
    }
    if (overBudget()) { stop('flood'); return; }
    if (!m || typeof m !== 'object' || m.v !== API || typeof m.type !== 'string') { strike(); return; }
    // A beat nobody asked for.
    if (m.type === 'beat') return;
    if (m.type === 'render') {
      var checked = HomeframeTree.check(m.tree);
      if (!checked.ok) {
        toFrame({ type: 'log', text: 'this card cannot be drawn: ' + checked.why });
        strike();
        return;
      }
      pendingTree = checked.tree;
      if (!renderTimer) renderTimer = setTimeout(flush, Math.max(0, BUDGET.renderMs - (Date.now() - lastRender)));
      return;
    }
    if (m.type === 'hello') {
      if (typeof m.api !== 'number') { strike(); return; }
      greeted = true;
      toFrame({ type: 'hello', api: m.api });
      return;
    }
    if (m.type === 'call') {
      var call = callOf(m);
      if (!call) { strike(); return; }
      if (call.refused) toTile({ type: 'result', id: call.refused, ok: false, code: 'not_allowed' });
      else toFrame(call);
      return;
    }
    strike();
  }

  function beat() {
    if (stopped) return;
    var now = Date.now();
    var held = lastTick && now - lastTick > BUDGET.beatMs + BUDGET.heldMs;
    lastTick = now;
    if (awaiting !== null) {
      ticksWaited += 1;
      // Never on one tick's word: after a pause of this thread's own, the answer may be a moment behind.
      if (ticksWaited >= 3 && now - sentAt >= BUDGET.deadMs) { stop('unresponsive'); return; }
      if (!held && waited(now - countFrom, now)) { busy(); return; }
      countFrom = now;
      return;
    }
    beatN += 1;
    awaiting = beatN;
    sentAt = now;
    countFrom = now;
    ticksWaited = 0;
    toTile({ type: 'beat', n: beatN });
  }

  function start(code) {
    started = true;
    try {
      // The API first, then the tile's script (frame.py): text handed to a worker, never run here.
      var url = URL.createObjectURL(new Blob([code], { type: 'text/javascript' }));
      tile = new Tile(url);
      // Some browsers fetch a worker's script after the constructor returns.
      setTimeout(function () { URL.revokeObjectURL(url); }, 10000);
    } catch (error) {
      stop('load');
      return;
    }
    tile.onmessage = fromTile;
    tile.onerror = function (event) {
      // The tile's own mistake: said for its author, and the watchdog decides the rest.
      toFrame({ type: 'log', text: 'the tile threw: ' + String(event && event.message).slice(0, 200) });
      if (event && event.preventDefault) event.preventDefault();
    };
    tile.onmessageerror = strike;
    beatTimer = setInterval(beat, BUDGET.beatMs);
  }

  /** From the frame, which is Homeframe's too. */
  scope.onmessage = function (event) {
    var m = event.data;
    if (!m || typeof m !== 'object') return;
    if (m.type === 'start') {
      if (!started) start(m.code);
    } else if (m.type === 'beat') {
      toFrame({ type: 'beat', n: m.n });
    } else if (m.type === 'init' || m.type === 'context' || m.type === 'state' || m.type === 'result' || m.type === 'event') {
      toTile(m);
    }
  };
})();
