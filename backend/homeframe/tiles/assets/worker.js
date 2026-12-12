/* Homeframe custom tiles: the tile API, version 2 (docs/CUSTOM-TILES.md).
 *
 * Runs first in the tile's worker, before the tile's script, and gives it
 * `homeframe`. A worker has no page: the tile describes its card as a tree
 * (`homeframe.render`) and hears presses back (`homeframe.on`). Everything
 * here is a convenience over messages the frame and the board check again,
 * so nothing in this file is a boundary. */
(function () {
  'use strict';
  var API = 2;
  var scope = self;
  var send = scope.postMessage.bind(scope);
  var context = null;
  var entities = {};
  var readyFns = [];
  var changeFns = [];
  var contextFns = [];
  var handlers = {};
  var pending = {};
  var nextId = 1;

  // Best effort, on top of the policy the worker inherits (no network of any
  // kind, no imported script, no eval): what a tile has no use for is not there.
  var gone = [
    'fetch', 'XMLHttpRequest', 'WebSocket', 'WebSocketStream', 'EventSource', 'WebTransport', 'importScripts',
    'Worker', 'SharedWorker', 'BroadcastChannel', 'indexedDB', 'caches', 'RTCPeerConnection',
    'RTCDataChannel', 'Notification', 'cookieStore', 'close'
  ];
  for (var g = 0; g < gone.length; g += 1) {
    for (var at = scope; at; at = Object.getPrototypeOf(at)) {
      try { delete at[gone[g]]; } catch (e) { /* fixed */ }
    }
    try { if (gone[g] in scope) Object.defineProperty(scope, gone[g], { value: undefined, writable: false, configurable: false }); } catch (e) { /* fixed */ }
  }

  function each(list, a, b) {
    for (var i = 0; i < list.length; i += 1) {
      try { list[i](a, b); } catch (error) { if (scope.console) console.error(error); }
    }
  }

  scope.addEventListener('message', function (event) {
    var m = event.data;
    if (!m || typeof m !== 'object') return;
    if (m.type === 'beat') {
      send({ v: API, type: 'beat', n: m.n });
    } else if (m.type === 'init') {
      entities = m.entities || {};
      context = { api: m.api, tile: m.tile, size: m.size, locale: m.locale, dark: Boolean(m.theme && m.theme.dark), entities: entities };
      var fns = readyFns;
      readyFns = [];
      each(fns, context);
    } else if (m.type === 'state') {
      entities[m.slot] = m.state;
      each(changeFns, m.slot, m.state);
    } else if (m.type === 'context' && context) {
      context.size = m.size;
      context.dark = Boolean(m.theme && m.theme.dark);
      each(contextFns, context);
    } else if (m.type === 'event') {
      var fn = handlers[m.id];
      if (typeof fn === 'function') each([fn], m.value, m.id);
    } else if (m.type === 'result') {
      var waiting = pending[m.id];
      delete pending[m.id];
      if (!waiting) return;
      if (m.ok) waiting.resolve({ ok: true });
      else {
        var error = new Error(m.error || m.code || 'failed');
        error.code = m.code || 'failed';
        waiting.reject(error);
      }
    }
  });

  var homeframe = {
    api: API,
    /** Run `fn(context)` once the board has answered (at once if it has). */
    ready: function (fn) {
      if (typeof fn !== 'function') return;
      if (context) each([fn], context);
      else readyFns.push(fn);
    },
    /** The latest state of one of the manifest's entities, or null. */
    entity: function (slot) {
      return Object.prototype.hasOwnProperty.call(entities, slot) ? entities[slot] : null;
    },
    /** Run `fn(slot, state)` whenever one of the tile's entities changes. */
    onChange: function (fn) {
      if (typeof fn === 'function') changeFns.push(fn);
    },
    /** Run `fn(context)` when the tile's size or the theme changes. */
    onContext: function (fn) {
      if (typeof fn === 'function') contextFns.push(fn);
    },
    /** Draw the card: a tree of plain nodes. The whole card each time. */
    render: function (tree) {
      send({ v: API, type: 'render', tree: tree });
    },
    /** Run `fn(value, id)` when the control with this id is pressed or changed. */
    on: function (id, fn) {
      if (typeof fn === 'function') handlers[id] = fn;
      else delete handlers[id];
    },
    /** Ask for an approved action on one of the tile's entities. */
    call: function (slot, action, data) {
      return new Promise(function (resolve, reject) {
        var id = nextId;
        nextId += 1;
        pending[id] = { resolve: resolve, reject: reject };
        send({ v: API, type: 'call', id: id, slot: slot, action: action, data: data || {} });
      });
    }
  };
  Object.freeze(homeframe);
  Object.defineProperty(scope, 'homeframe', { value: homeframe, writable: false, configurable: false });
  send({ v: API, type: 'hello', api: API });
})();
