/* Homeframe custom tiles: the frame's relay (docs/CUSTOM-TILES.md).
 *
 * This is Homeframe's code, not the tile's. It runs in the outer sandboxed
 * frame and does two things: it hands the board's message port to the tile's
 * own frame (the inner one), once and only to it, and it tells the board when
 * that frame tried to go somewhere else. This document's policy lets the inner
 * frame load nothing (frame-src 'none'), so the port can only ever reach the
 * tile's document. Written for old browsers: no arrow functions, no let. */
(function () {
  'use strict';
  var frame = document.getElementById('hf-tile');
  var loads = 0;
  var port = null;
  var ready = false;
  var sent = false;

  function tell(type, reason) {
    var message = { hf: 'frame', v: 1, type: type };
    if (reason) message.reason = reason;
    parent.postMessage(message, '*');
  }

  function pass() {
    if (!port || !ready || sent || loads > 1) return;
    sent = true;
    frame.contentWindow.postMessage({ hf: 'frame', v: 1, type: 'port' }, '*', [port]);
  }

  frame.addEventListener('load', function () {
    loads += 1;
    // The tile's document loads once. A second load is the tile sending its
    // frame elsewhere: blocked by the policy, and the tile is stopped.
    if (loads > 1) tell('violation', 'navigation');
  });

  window.addEventListener('message', function (event) {
    var data = event.data;
    if (!data || typeof data !== 'object') return;
    if (event.source === parent && data.hf === 'board' && data.type === 'port') {
      if (!port && event.ports && event.ports[0]) {
        port = event.ports[0];
        pass();
      }
    } else if (event.source === frame.contentWindow && data.hf === 'tile' && data.type === 'ready') {
      ready = true;
      pass();
    }
  });

  tell('boot');
})();
