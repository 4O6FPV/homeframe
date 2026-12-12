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
 *   that never yields), floods, or keeps sending what is not the protocol is
 *   terminated at once, and the frame is told why.
 *
 * A worker has no page: nothing here can be reached by the tile but through
 * the messages it posts. */
(function () {
  'use strict';
  var API = 2;
  var BUDGET = {
    // A beat this often; this many in a row unanswered and the tile's worker is terminated.
    beatMs: 1500,
    missedBeats: 2,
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
  var missed = 0;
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

  function fromTile(event) {
    if (stopped) return;
    if (overBudget()) { stop('flood'); return; }
    var m = event.data;
    if (!m || typeof m !== 'object' || m.v !== API || typeof m.type !== 'string') { strike(); return; }
    if (m.type === 'beat') {
      if (m.n === awaiting) { awaiting = null; missed = 0; }
      return;
    }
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
    if (awaiting !== null) {
      missed += 1;
      if (missed >= BUDGET.missedBeats) { stop('unresponsive'); return; }
    }
    beatN += 1;
    awaiting = beatN;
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
