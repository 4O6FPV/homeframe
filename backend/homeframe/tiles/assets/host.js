/* Homeframe custom tiles: the tile's frame (docs/CUSTOM-TILES.md, API 2).
 *
 * This is Homeframe's code, not the tile's. No tile code ever runs in this
 * page. It runs two workers down: this page starts the keeper (keeper.js,
 * Homeframe's), and the keeper starts the tile's worker and stands between
 * it and this page. What arrives here has already been checked and counted
 * on the keeper's thread; this page checks it again and is the only thing
 * that turns any of it into something on the glass:
 *
 * - the card is built from a tree that passed `HomeframeTree.check` (tree.js):
 *   elements are made here by type, text goes in as text, and nothing a tile
 *   sent is ever parsed as markup, used as an address, a style or a script;
 * - a call for the house is passed up to the board as a few checked fields.
 *   The board checks it against the tile's grant, and the server again;
 * - a tile the keeper ended (it stopped answering, flooded, or kept sending
 *   what is not the protocol) is reported to the board, which draws the plain
 *   card.
 *
 * Written for old browsers: no arrow functions, no let. */
(function () {
  'use strict';
  var API = 2;
  var BUDGET = {
    // The keeper is asked this often whether it is there; this many unanswered and the tile is ended.
    beatMs: 2000,
    missedBeats: 3,
    // What the keeper lets through is already counted; more than this in the window means it is not the keeper.
    messages: 200,
    messagesWindowMs: 10000,
    // A slider being dragged tells the tile at most this often.
    inputMs: 150
  };
  var STOPS = ['load', 'unresponsive', 'flood', 'protocol'];
  var SLOT = /^[a-z][a-z0-9_]{0,31}$/;
  var ACTION = /^[a-z_]{1,40}\.[a-z_]{1,40}$/;
  var SVG = 'http://www.w3.org/2000/svg';
  // The built-in icons: a 24 by 24 box, drawn as strokes. A tile names one; it never sends a shape.
  var ICONS = {
    alert: 'M12 4 3 20h18L12 4zM12 10v5M12 17.5v.5',
    bolt: 'M13 3 5 14h6l-1 7 8-11h-6l1-7z',
    bulb: 'M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.7.7 1 1.5 1 2.5h6c0-1 .3-1.8 1-2.5A6 6 0 0 0 12 3z',
    check: 'M5 12.5 10 17.5 19 7',
    clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2',
    down: 'M12 5v14M6 13l6 6 6-6',
    droplet: 'M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11z',
    fan: 'M12 12c0-4 1-8 4-8s3 5-4 8zM12 12c4 0 8 1 8 4s-5 3-8-4zM12 12c0 4-1 8-4 8s-3-5 4-8zM12 12c-4 0-8-1-8-4s5-3 8 4z',
    flame: 'M12 3c1 4 5 5.5 5 10a5 5 0 0 1-10 0c0-2 1-3.5 2-4.5 0 2 1 3 2 3 0-3-1-5 1-8.5z',
    home: 'M4 11 12 4l8 7M6 10v10h12V10M10 20v-6h4v6',
    leaf: 'M5 19c0-9 5-14 15-14 0 10-5 15-14 15M5 19c3-5 6-8 10-10',
    minus: 'M5 12h14',
    moon: 'M20 14A8 8 0 0 1 10 4a8 8 0 1 0 10 10z',
    music: 'M9 18V6l10-2v12M9 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM19 16a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z',
    pause: 'M8 5v14M16 5v14',
    play: 'M7 4.5v15l12-7.5-12-7.5z',
    plug: 'M9 3v5M15 3v5M7 8h10v3a5 5 0 0 1-10 0V8zM12 16v5',
    plus: 'M12 5v14M5 12h14',
    power: 'M12 3v9M6.5 6.5a8 8 0 1 0 11 0',
    snow: 'M12 3v18M4.2 7.5l15.6 9M19.8 7.5l-15.6 9',
    sun: 'M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5 19 19M19 5l-1.5 1.5M6.5 17.5 5 19',
    thermometer: 'M10 14V5a2 2 0 1 1 4 0v9a4 4 0 1 1-4 0z',
    up: 'M12 19V5M6 11l6-6 6 6',
    wind: 'M3 9h11a3 3 0 1 0-3-3M3 14h15a3 3 0 1 1-3 3M3 19h7'
  };

  var root = document.getElementById('tile');
  var port = null;
  var keeper = null;
  var stopped = false;
  var stamps = [];
  var beatN = 0;
  var awaiting = null;
  var missed = 0;
  var beatTimer = null;
  var pendingTree = null;
  var dragging = false;

  function toBoard(message) {
    if (!port) return;
    message.v = API;
    try { port.postMessage(message); } catch (error) { /* the board is gone */ }
  }

  function toKeeper(message) {
    if (stopped || !keeper) return;
    message.v = API;
    try { keeper.postMessage(message); } catch (error) { /* gone */ }
  }

  /** The end of this tile on this screen: both workers are gone at once, the board draws the plain card. */
  function stop(reason) {
    if (stopped) return;
    stopped = true;
    // Ending the keeper ends the tile's worker with it.
    if (keeper) { try { keeper.terminate(); } catch (error) { /* gone */ } }
    keeper = null;
    clearInterval(beatTimer);
    pendingTree = null;
    while (root.firstChild) root.removeChild(root.firstChild);
    toBoard({ type: 'stop', reason: reason });
  }

  function overBudget() {
    var now = Date.now();
    while (stamps.length && now - stamps[0] >= BUDGET.messagesWindowMs) stamps.shift();
    if (stamps.length >= BUDGET.messages) return true;
    stamps.push(now);
    return false;
  }

  /* --- the renderer ---------------------------------------------------------- */

  function el(tag, className) {
    var node = document.createElement(tag);
    node.className = className;
    return node;
  }

  function classes(base, node, names) {
    var out = base;
    for (var i = 0; i < names.length; i += 1) {
      var value = node[names[i]];
      // Tokens only: tree.js let through nothing but the names in its lists.
      if (typeof value === 'string') out += ' ' + names[i] + '-' + value;
      else if (value === true) out += ' is-' + names[i];
    }
    return out;
  }

  function fraction(node) {
    return (node.value - node.min) / (node.max - node.min);
  }

  function emit(id, value) {
    var message = { type: 'event', id: id };
    if (value !== undefined) message.value = value;
    toKeeper(message);
  }

  function children(into, list) {
    for (var i = 0; i < list.length; i += 1) into.appendChild(build(list[i]));
  }

  function build(node) {
    var out;
    var label;
    if (node.type === 'text') {
      out = el('span', classes('hf-text', node, ['size', 'tone', 'weight', 'align', 'wrap', 'grow']));
      out.setAttribute('dir', 'auto');
      out.textContent = node.text;
      return out;
    }
    if (node.type === 'row' || node.type === 'column') {
      out = el('div', classes('hf-' + node.type, node, ['gap', 'align', 'justify', 'pad', 'grow']));
      children(out, node.children);
      return out;
    }
    if (node.type === 'icon') {
      out = document.createElementNS(SVG, 'svg');
      out.setAttribute('class', classes('hf-icon', node, ['size', 'tone']));
      out.setAttribute('viewBox', '0 0 24 24');
      out.setAttribute('aria-hidden', 'true');
      var path = document.createElementNS(SVG, 'path');
      path.setAttribute('d', ICONS[node.name]);
      out.appendChild(path);
      return out;
    }
    if (node.type === 'bar') {
      out = el('div', classes('hf-bar', node, ['tone']));
      out.setAttribute('role', 'meter');
      out.setAttribute('aria-valuemin', String(node.min));
      out.setAttribute('aria-valuemax', String(node.max));
      out.setAttribute('aria-valuenow', String(node.value));
      if (node.label) out.setAttribute('aria-label', node.label);
      var fill = el('div', 'hf-bar__fill');
      fill.style.width = (fraction(node) * 100).toFixed(2) + '%';
      out.appendChild(fill);
      return out;
    }
    if (node.type === 'gauge') {
      out = el('div', classes('hf-gauge', node, ['tone']));
      out.setAttribute('role', 'meter');
      out.setAttribute('aria-valuemin', String(node.min));
      out.setAttribute('aria-valuemax', String(node.max));
      out.setAttribute('aria-valuenow', String(node.value));
      if (node.label) out.setAttribute('aria-label', node.label);
      var svg = document.createElementNS(SVG, 'svg');
      svg.setAttribute('viewBox', '0 0 100 56');
      svg.setAttribute('aria-hidden', 'true');
      var arc = 'M10 50A40 40 0 0 1 90 50';
      var length = Math.PI * 40;
      var track = document.createElementNS(SVG, 'path');
      track.setAttribute('class', 'hf-gauge__track');
      track.setAttribute('d', arc);
      var value = document.createElementNS(SVG, 'path');
      value.setAttribute('class', 'hf-gauge__value');
      value.setAttribute('d', arc);
      value.setAttribute('stroke-dasharray', (fraction(node) * length).toFixed(2) + ' ' + (length + 1).toFixed(2));
      svg.appendChild(track);
      svg.appendChild(value);
      out.appendChild(svg);
      if (node.text) {
        label = el('span', 'hf-gauge__text');
        label.textContent = node.text;
        out.appendChild(label);
      }
      return out;
    }
    if (node.type === 'button') {
      out = el('button', classes('hf-button', node, ['variant', 'tone', 'grow']));
      out.type = 'button';
      if (node.disabled) out.disabled = true;
      if (typeof node.pressed === 'boolean') out.setAttribute('aria-pressed', node.pressed ? 'true' : 'false');
      if (node.children) children(out, node.children);
      if (node.label) {
        if (node.children) out.setAttribute('aria-label', node.label);
        else {
          label = el('span', 'hf-text');
          label.setAttribute('dir', 'auto');
          label.textContent = node.label;
          out.appendChild(label);
        }
      }
      out.addEventListener('click', function () { emit(node.id); });
      return out;
    }
    if (node.type === 'toggle') {
      out = el('button', 'hf-toggle' + (node.on ? ' is-on' : ''));
      out.type = 'button';
      out.setAttribute('role', 'switch');
      out.setAttribute('aria-checked', node.on ? 'true' : 'false');
      if (node.label) out.setAttribute('aria-label', node.label);
      if (node.disabled) out.disabled = true;
      out.appendChild(el('span', 'hf-toggle__knob'));
      // The tile says what is on: a press asks, the next tree answers.
      out.addEventListener('click', function () { emit(node.id, !node.on); });
      return out;
    }
    // slider
    out = el('input', 'hf-slider');
    out.type = 'range';
    out.min = String(node.min);
    out.max = String(node.max);
    out.step = String(typeof node.step === 'number' ? node.step : 1);
    out.value = String(node.value);
    if (node.label) out.setAttribute('aria-label', node.label);
    if (node.disabled) out.disabled = true;
    var last = 0;
    var later = null;
    function tell() {
      clearTimeout(later);
      later = null;
      last = Date.now();
      var number = Number(out.value);
      if (isFinite(number)) emit(node.id, number);
    }
    out.addEventListener('pointerdown', function () { dragging = true; });
    out.addEventListener('input', function () {
      if (Date.now() - last >= BUDGET.inputMs) tell();
      else if (!later) later = setTimeout(tell, BUDGET.inputMs);
    });
    out.addEventListener('change', function () {
      dragging = false;
      tell();
      draw();
    });
    return out;
  }

  function draw() {
    // A slider under a finger is not replaced mid-drag: the latest tree waits for the release.
    if (stopped || !pendingTree || dragging) return;
    var tree = pendingTree;
    pendingTree = null;
    var next = build(tree);
    while (root.firstChild) root.removeChild(root.firstChild);
    root.appendChild(next);
  }

  window.addEventListener('pointerup', function () {
    if (!dragging) return;
    dragging = false;
    draw();
  });
  window.addEventListener('pointercancel', function () {
    dragging = false;
    draw();
  });

  /* --- the keeper ------------------------------------------------------------ */

  function fromKeeper(event) {
    if (stopped) return;
    if (overBudget()) { stop('flood'); return; }
    var m = event.data;
    if (!m || typeof m !== 'object' || m.v !== API || typeof m.type !== 'string') { stop('protocol'); return; }
    if (m.type === 'beat') {
      if (m.n === awaiting) { awaiting = null; missed = 0; }
    } else if (m.type === 'render') {
      // Checked on the keeper's thread already; checked again here, where it becomes elements.
      var checked = HomeframeTree.check(m.tree);
      if (!checked.ok) { stop('protocol'); return; }
      pendingTree = checked.tree;
      draw();
    } else if (m.type === 'hello') {
      if (typeof m.api === 'number') toBoard({ type: 'hello', api: m.api });
    } else if (m.type === 'call') {
      if (typeof m.id !== 'number' || typeof m.slot !== 'string' || typeof m.action !== 'string') { stop('protocol'); return; }
      if (!SLOT.test(m.slot) || !ACTION.test(m.action) || !m.data || typeof m.data !== 'object') { stop('protocol'); return; }
      toBoard({ type: 'call', id: m.id, slot: m.slot, action: m.action, data: m.data });
    } else if (m.type === 'stop') {
      stop(STOPS.indexOf(m.reason) === -1 ? 'protocol' : m.reason);
    } else if (m.type === 'log') {
      // For the tile's author, in the console of this frame: why a card was not drawn, or what the tile threw.
      if (window.console && typeof m.text === 'string') console.warn('Homeframe tile: ' + m.text.slice(0, 300));
    } else stop('protocol');
  }

  function beat() {
    if (stopped) return;
    if (awaiting !== null) {
      missed += 1;
      if (missed >= BUDGET.missedBeats) { stop('unresponsive'); return; }
    }
    beatN += 1;
    awaiting = beatN;
    toKeeper({ type: 'beat', n: beatN });
  }

  function theme(m) {
    var style = document.documentElement.style;
    var colors = m.theme && typeof m.theme === 'object' ? m.theme : {};
    var names = ['text', 'muted', 'accent'];
    for (var i = 0; i < names.length; i += 1) {
      if (typeof colors[names[i]] === 'string') style.setProperty('--hf-' + names[i], colors[names[i]]);
    }
    var size = m.size === 's' || m.size === 'l' ? m.size : 'm';
    document.documentElement.setAttribute('data-size', size);
  }

  /** From the board, which built every field itself: on to the tile, and the theme applied here. */
  function fromBoard(event) {
    var m = event.data;
    if (!m || typeof m !== 'object') return;
    if (m.type === 'ping') {
      // This page answers for itself; whether the tile still answers is the keeper's business.
      toBoard({ type: 'pong', n: m.n });
      return;
    }
    if (m.type === 'init' || m.type === 'context') theme(m);
    if (m.type === 'init' || m.type === 'context' || m.type === 'state' || m.type === 'result') toKeeper(m);
  }

  /** The text of one of the page's inert code blocks (base64, in an element no browser runs). */
  function held(id) {
    var raw = atob(document.getElementById(id).textContent);
    var bytes = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
    return bytes;
  }

  function start() {
    try {
      // The keeper: Homeframe's code, on a thread of its own. It is handed the
      // tile's script as bytes and starts the tile's worker itself.
      var url = URL.createObjectURL(new Blob([held('hf-keeper')], { type: 'text/javascript' }));
      keeper = new Worker(url);
      // Let go of the address once the worker has had time to read it: some
      // browsers fetch a worker's script after the constructor returns.
      setTimeout(function () { URL.revokeObjectURL(url); }, 10000);
      keeper.onmessage = fromKeeper;
      keeper.onerror = function () { stop('load'); };
      var code = held('hf-code');
      keeper.postMessage({ v: API, type: 'start', code: code.buffer }, [code.buffer]);
    } catch (error) {
      stop('load');
      return;
    }
    beatTimer = setInterval(beat, BUDGET.beatMs);
  }

  window.addEventListener('message', function (event) {
    var m = event.data;
    if (port || event.source !== parent || !m || m.hf !== 'frame' || m.type !== 'port') return;
    if (!event.ports || !event.ports[0]) return;
    port = event.ports[0];
    port.onmessage = fromBoard;
    start();
  });

  parent.postMessage({ hf: 'tile', v: 1, type: 'ready' }, '*');
})();
