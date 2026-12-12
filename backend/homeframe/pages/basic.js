// The basic face (basic.html, docs/BASIC-FACE.md): the page a paired screen
// shows in a browser too old for the boards (iOS 12 to 15.3).
//
// ES5 on purpose, and only what WebKit had in iOS 12: var and function, XHR,
// click. No modules, promises, fetch, arrow functions, template strings,
// Pointer Events or observers; frontend/src/core/basic-face-guard.test.js
// parses this file as ES5 and fails on any of them.
//
// The server sends a model (panels/basic_face.py) with every word already
// said, in the page and again every `poll_s` seconds. This script draws it,
// keeps the clock (the house's time, not the iPad's), sends a tap on a tile
// or a scene, and backs off when the server is away. A tile or a scene the
// board guards asks for the house's PIN on a pad first: the digits live in one
// variable while the pad is up, go to the server with the tap, and are never
// written to the page, a cookie or storage (the server checks them).
(function () {
  'use strict';

  var root = document.documentElement;
  var base = root.getAttribute('data-base') || '';
  // The server writes a path prefix here ("" or "/something"), used for this
  // page's own requests. Leaving the page never uses it: this page lives at
  // <prefix>/basic, so 'panel', 'pair' and 'pages/...' are its neighbors, and
  // nothing read from the page reaches location.replace.
  if (!/^(\/[A-Za-z0-9._~-]+)*$/.test(base)) base = '';

  // Too old even for this (no JSON, XHR, classList or flexbox): the page that
  // says so. Before anything else, in the oldest syntax there is.
  var style = root.style;
  if (!window.JSON || !window.XMLHttpRequest || !document.querySelector
      || !('classList' in root) || !('flex' in style || 'webkitFlex' in style)) {
    location.replace('pages/unsupported.html');
    return;
  }
  // New enough for the boards (the iPad was updated): the full screen. `keep=1`
  // stays here, for looking at this page from a current browser.
  if (typeof [].at === 'function' && typeof Object.hasOwn === 'function'
      && !/[?&]keep=1(&|$)/.test(location.search)) {
    location.replace('panel');
    return;
  }

  // The Home Screen pass (panels/home_link.py), kept in this page's address:
  // "Add to Home Screen" makes an icon for the address as it is now, and a
  // Home Screen page starts without Safari's cookies. The icon's first opening
  // spends the pass for a key of the icon's own (a cookie there); the server
  // then shows the next pass in each poll's answer, and the address follows
  // (`take`), so a new icon can still be made from Safari.
  var hist = window.history;
  function keepHome(home) {
    if (/^[A-Za-z0-9._-]+$/.test(home) && hist && hist.replaceState
        && location.search.indexOf('home=' + home) < 0) {
      try {
        hist.replaceState(null, '',
          'basic?' + (/[?&]keep=1(&|$)/.test(location.search) ? 'keep=1&' : '') + 'home=' + home);
      } catch (e) { /* the address stays as it was; the cookie still works */ }
    }
  }
  keepHome(root.getAttribute('data-home') || '');

  var MAX_BACKOFF_MS = 300000;
  var REQUEST_MS = 10000;
  var HOLD_MS = 4000;      // how long a tap's own answer outranks a poll
  var PIN_IDLE_MS = 30000; // an untouched PIN pad puts itself away
  var PIN_MIN = 4;
  var PIN_MAX = 12;
  var RAN_MS = 2000;       // how long a scene just run stays outlined
  var SHIFT_MS = 300000;   // the burn-in shift: a few pixels every five minutes
  var SHIFTS = [[0, 0], [3, 2], [-2, 3], [-3, -2], [2, -3]];

  var model = null;
  var skew = 0;            // the server's clock minus this device's, ms
  var failures = 0;
  var timer = null;
  var pending = {};        // tile key -> { on: bool, until: ms }
  var scenesNow = {};      // scene key -> 'busy' (asked) or 'ran' (just run)
  var pinFor = null;       // what the pad is up for: { scene: bool, key: string }
  var pinTyped = '';       // the digits so far; emptied when sent or put away
  var pinTimer = null;
  var drawn = { tiles: '', scenes: '', events: '', clock: '' };
  // The ok-to-wake clock's pictures: emoji every old iPad draws, in color.
  var OKWAKE_PICS = { night: '\uD83C\uDF19', almost: '\uD83C\uDF05', ok: '\u2600\uFE0F' };
  var shift = 0;
  var noteTimer = null;

  function el(id) { return document.getElementById(id); }

  function say(node, value) {
    var next = value == null ? '' : String(value);
    if (node.textContent !== next) node.textContent = next;
  }

  function show(node, yes) {
    if (yes) node.removeAttribute('hidden'); else node.setAttribute('hidden', '');
  }

  function localDigits(text) {
    var map = model && model.digits;
    if (!map) return text;
    return String(text).replace(/[0-9]/g, function (d) { return map.charAt(Number(d)); });
  }

  function two(n) { return n < 10 ? '0' + n : String(n); }

  // --- the clock ----------------------------------------------------------------

  function tick() {
    if (!model) return;
    // The house's wall time: the server's now, plus its zone's offset, read
    // off the UTC fields so this device's own zone never enters into it.
    var t = new Date(Date.now() + skew + model.offset_min * 60000);
    var h = t.getUTCHours();
    var m = t.getUTCMinutes();
    var text;
    var suffix = '';
    if (model.hour12) {
      suffix = h < 12 ? model.am : model.pm;
      text = (h % 12 || 12) + ':' + two(m);
    } else {
      text = two(h) + ':' + two(m);
    }
    if (drawn.clock === text + suffix) return;
    drawn.clock = text + suffix;
    say(el('time'), localDigits(text));
    say(el('ampm'), suffix);
  }

  // --- drawing ------------------------------------------------------------------

  function colors(c) {
    var names = {
      ground: '--ground', surface: '--surface', ink: '--ink', dim: '--dim',
      accent: '--accent', accent_ink: '--accent-ink'
    };
    var key;
    for (key in names) {
      if (Object.prototype.hasOwnProperty.call(names, key)
          && c && /^#[0-9a-fA-F]{6}$/.test(c[key] || '')) {
        root.style.setProperty(names[key], c[key]);
      }
    }
  }

  function span(cls, text) {
    var node = document.createElement('span');
    node.className = cls;
    node.textContent = text == null ? '' : String(text);
    return node;
  }

  function tileOn(tile) {
    var held = pending[tile.key];
    if (held && held.until > Date.now()) return held.on;
    if (held) delete pending[tile.key];
    return tile.on === true;
  }

  function drawTiles(tiles) {
    var now = [];
    var i;
    for (i = 0; i < tiles.length; i += 1) {
      now.push([tiles[i].key, tiles[i].label, tiles[i].state, tileOn(tiles[i]), !!tiles[i].can,
        pending[tiles[i].key] ? 1 : 0]);
    }
    var mark = JSON.stringify(now);
    if (mark === drawn.tiles) return;
    drawn.tiles = mark;
    var box = el('tiles');
    while (box.firstChild) box.removeChild(box.firstChild);
    for (i = 0; i < tiles.length; i += 1) {
      var tile = tiles[i];
      var node = document.createElement(tile.can ? 'button' : 'div');
      var on = tileOn(tile);
      node.className = 'tile' + (on ? ' on' : '') + (pending[tile.key] ? ' busy' : '');
      if (tile.can) {
        node.setAttribute('type', 'button');
        node.setAttribute('data-key', tile.key);
        node.setAttribute('aria-pressed', on ? 'true' : 'false');
      }
      node.appendChild(span('tile-label', tile.label));
      // A tap's own answer shows at once; the words follow with the next poll.
      node.appendChild(span('tile-state', pending[tile.key] ? '' : tile.state));
      box.appendChild(node);
    }
  }

  function drawScenes(scenes) {
    var now = [];
    var i;
    for (i = 0; i < scenes.length; i += 1) {
      now.push([scenes[i].key, scenes[i].label, scenesNow[scenes[i].key] || '']);
    }
    var mark = JSON.stringify(now);
    if (mark === drawn.scenes) return;
    drawn.scenes = mark;
    var box = el('scenes');
    while (box.firstChild) box.removeChild(box.firstChild);
    for (i = 0; i < scenes.length; i += 1) {
      var node = document.createElement('button');
      var how = scenesNow[scenes[i].key];
      node.className = 'scene' + (how ? ' ' + how : '');
      node.setAttribute('type', 'button');
      node.setAttribute('data-scene', scenes[i].key);
      node.textContent = scenes[i].label == null ? '' : String(scenes[i].label);
      box.appendChild(node);
    }
    show(box, scenes.length > 0);
  }

  function drawEvents(events) {
    var mark = JSON.stringify(events);
    if (mark === drawn.events) return;
    drawn.events = mark;
    var list = el('events');
    while (list.firstChild) list.removeChild(list.firstChild);
    for (var i = 0; i < events.length; i += 1) {
      var item = document.createElement('li');
      item.appendChild(span('when', events[i].when));
      item.appendChild(span('what', events[i].title));
      list.appendChild(item);
    }
    show(list, events.length > 0);
  }

  function note(text, forMs) {
    var node = el('note');
    clearTimeout(noteTimer);
    say(node, text);
    show(node, !!text);
    if (text && forMs) noteTimer = setTimeout(standing, forMs);
  }

  // The standing line: the model's own problem, or that the server is away.
  function standing() {
    if (failures >= 2 && model) note(model.words.reconnecting);
    else note(model && model.problem ? model.problem : '');
  }

  function draw() {
    if (!model) return;
    var tiles = model.tiles || [];
    var scenes = model.scenes || [];
    colors(model.colors);
    root.setAttribute('lang', model.lang || 'en');
    root.setAttribute('dir', model.dir === 'rtl' ? 'rtl' : 'ltr');
    document.body.className = (model.night ? 'night' : '') + (tiles.length || scenes.length ? '' : ' no-tiles');
    say(el('title'), model.title);
    say(el('date'), model.date);
    var w = model.weather;
    show(el('weather'), !!w);
    if (w) {
      say(el('temp'), w.temperature);
      say(el('cond'), w.condition);
      var hilo = [];
      if (w.high) hilo.push(w.high);
      if (w.low) hilo.push(w.low);
      say(el('hilo'), hilo.join(' · '));
    }
    // The ok-to-wake clock (#136): a moon, a rising sun or a sun, and its words.
    var wake = model.okwake;
    show(el('okwake'), !!wake);
    if (wake) {
      el('okwake').className = 'okwake okwake-' + wake.stage;
      say(el('okwake-pic'), OKWAKE_PICS[wake.stage] || '');
      say(el('okwake-text'), wake.text);
    }
    show(el('trash'), !!model.trash);
    if (model.trash) say(el('trash'), model.trash);
    drawEvents(model.events || []);
    drawTiles(tiles);
    drawScenes(scenes);
    drawn.clock = '';
    tick();
  }

  // --- talking to the server ------------------------------------------------------

  function cookie(name) {
    var parts = document.cookie ? document.cookie.split('; ') : [];
    for (var i = 0; i < parts.length; i += 1) {
      var at = parts[i].indexOf('=');
      if (parts[i].slice(0, at) === name) return decodeURIComponent(parts[i].slice(at + 1));
    }
    return '';
  }

  function request(method, path, body, done) {
    var xhr = new XMLHttpRequest();
    var over = false;
    function finish(status, data) {
      if (over) return;
      over = true;
      done(status, data);
    }
    xhr.open(method, base + path, true);
    xhr.timeout = REQUEST_MS;
    xhr.setRequestHeader('Accept', 'application/json');
    if (body) {
      xhr.setRequestHeader('Content-Type', 'application/json');
      xhr.setRequestHeader(root.getAttribute('data-csrf-header') || 'X-CSRF-Token',
        cookie(root.getAttribute('data-csrf-cookie') || ''));
    }
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      var data = null;
      try { data = JSON.parse(xhr.responseText); } catch (e) { data = null; }
      finish(xhr.status, data);
    };
    xhr.onerror = function () { finish(0, null); };
    xhr.ontimeout = function () { finish(0, null); };
    xhr.send(body ? JSON.stringify(body) : null);
  }

  function take(next) {
    var first = model;
    // A deploy changed this page: load the new one (once; a page that is
    // already the newest never hears a different build).
    if (first && next.build && first.build && next.build !== first.build) {
      location.reload();
      return;
    }
    model = next;
    if (typeof next.home === 'string') keepHome(next.home);
    if (typeof next.now_ms === 'number') skew = next.now_ms - Date.now();
    // A tap the house has answered is no longer waited on.
    var tiles = next.tiles || [];
    for (var i = 0; i < tiles.length; i += 1) {
      var held = pending[tiles[i].key];
      if (held && tiles[i].on === held.on) delete pending[tiles[i].key];
    }
    draw();
  }

  // Whether a tap still waits for the house (an expired wait is dropped).
  function settling() {
    var any = false;
    var key;
    for (key in pending) {
      if (!Object.prototype.hasOwnProperty.call(pending, key)) continue;
      if (pending[key].until > Date.now()) any = true; else delete pending[key];
    }
    return any;
  }

  function schedule(ms) {
    clearTimeout(timer);
    timer = setTimeout(poll, ms);
  }

  function poll() {
    clearTimeout(timer);
    request('GET', '/api/basic/face', null, function (status_, data) {
      var every = ((model && model.poll_s) || 20) * 1000;
      if (status_ === 200 && data && data.v) {
        failures = 0;
        take(data);
        standing();
        schedule(settling() ? Math.min(every, 1500) : every);
        return;
      }
      if (status_ === 401) {
        // Unpaired in the admin: say so, then show a code to pair again.
        note(model ? model.words.unpaired : '');
        setTimeout(function () { location.replace('pair'); }, 8000);
        return;
      }
      failures += 1;
      standing();
      schedule(Math.min(every * Math.pow(2, Math.min(failures, 8)), MAX_BACKOFF_MS));
    });
  }

  // --- the PIN pad ------------------------------------------------------------------

  function pinDraw() {
    var dots = '';
    for (var i = 0; i < pinTyped.length; i += 1) dots += '\u2022';
    say(el('pin-dots'), dots || '\u00a0');
    if (pinTyped.length >= PIN_MIN) el('pin-ok').removeAttribute('disabled');
    else el('pin-ok').setAttribute('disabled', '');
  }

  function pinClose() {
    clearTimeout(pinTimer);
    pinFor = null;
    pinTyped = '';
    pinDraw();
    say(el('pin-error'), '');
    show(el('pin'), false);
  }

  function pinIdle() {
    clearTimeout(pinTimer);
    pinTimer = setTimeout(pinClose, PIN_IDLE_MS);
  }

  // Up for a tile or a scene; `error` when the PIN just tried was wrong.
  function pinOpen(what, error) {
    var words = (model && model.words) || {};
    var keys = el('pin-keys').getElementsByTagName('button');
    for (var i = 0; i < keys.length; i += 1) {
      var digit = keys[i].getAttribute('data-pin');
      if (/^[0-9]$/.test(digit)) say(keys[i], localDigits(digit));
    }
    pinFor = what;
    pinTyped = '';
    say(el('pin-title'), words.pin_title);
    say(el('pin-ok'), words.pin_ok);
    say(el('pin-cancel'), words.pin_cancel);
    say(el('pin-back'), words.pin_delete);
    say(el('pin-error'), error || '');
    pinDraw();
    show(el('pin'), true);
    pinIdle();
  }

  function pinPress(what) {
    if (!pinFor) return;
    pinIdle();
    if (what === 'cancel') { pinClose(); return; }
    if (what === 'ok') {
      if (pinTyped.length < PIN_MIN) return;
      var go = pinFor;
      var pin = pinTyped;
      pinClose();
      if (go.scene) runScene(go.key, pin); else tap(go.key, pin);
      return;
    }
    if (what === 'back') pinTyped = pinTyped.slice(0, -1);
    else if (/^[0-9]$/.test(what) && pinTyped.length < PIN_MAX) pinTyped += what;
    say(el('pin-error'), '');
    pinDraw();
  }

  el('pin-keys').addEventListener('click', function (event) {
    var node = event.target;
    while (node && node !== this) {
      if (node.getAttribute && node.getAttribute('data-pin')) {
        pinPress(node.getAttribute('data-pin'));
        return;
      }
      node = node.parentNode;
    }
  }, false);

  // The server asks for the PIN (none sent, or the one sent was wrong: then
  // its words say so). True when the pad went up for it.
  function pinAsked(data, what, pin) {
    if (!data || data.code !== 'pin_required') return false;
    pinOpen(what, pin && typeof data.error === 'string' ? data.error : '');
    return true;
  }

  // --- a tap ----------------------------------------------------------------------

  function tileFor(key) {
    var tiles = (model && model.tiles) || [];
    for (var i = 0; i < tiles.length; i += 1) if (tiles[i].key === key) return tiles[i];
    return null;
  }

  function tap(key, pin) {
    var tile = tileFor(key);
    if (!tile || !tile.can || pending[key]) return;
    if (tile.pin && !pin) { pinOpen({ scene: false, key: key }); return; }
    var on = !tileOn(tile);
    var body = { key: key, on: on };
    if (pin) body.pin = pin;
    pending[key] = { on: on, until: Date.now() + HOLD_MS };
    drawTiles(model.tiles);
    request('POST', '/api/basic/tile', body, function (status_, data) {
      if (status_ === 200 && data && data.ok) {
        // The house answers on its own time: look soon, keep the tap until then.
        schedule(1200);
        return;
      }
      delete pending[key];
      drawTiles(model.tiles);
      if (pinAsked(data, { scene: false, key: key }, pin)) return;
      note((data && typeof data.error === 'string' && data.error) || model.words.failed, 5000);
      if (status_ === 401) schedule(0);
    });
  }

  el('tiles').addEventListener('click', function (event) {
    var node = event.target;
    while (node && node !== this) {
      if (node.getAttribute && node.getAttribute('data-key')) {
        tap(node.getAttribute('data-key'));
        return;
      }
      node = node.parentNode;
    }
  }, false);

  // --- a scene ---------------------------------------------------------------------

  function sceneFor(key) {
    var scenes = (model && model.scenes) || [];
    for (var i = 0; i < scenes.length; i += 1) if (scenes[i].key === key) return scenes[i];
    return null;
  }

  function sceneIs(key, how) {
    if (how) scenesNow[key] = how; else delete scenesNow[key];
    drawScenes((model && model.scenes) || []);
  }

  function runScene(key, pin) {
    var scene = sceneFor(key);
    if (!scene || scenesNow[key] === 'busy') return;
    if (scene.pin && !pin) { pinOpen({ scene: true, key: key }); return; }
    var body = { key: key };
    if (pin) body.pin = pin;
    sceneIs(key, 'busy');
    request('POST', '/api/basic/scene', body, function (status_, data) {
      if (status_ === 200 && data && data.ok) {
        sceneIs(key, 'ran');
        setTimeout(function () { if (scenesNow[key] === 'ran') sceneIs(key, ''); }, RAN_MS);
        // What the scene changed shows on the tiles: look soon.
        schedule(1200);
        return;
      }
      sceneIs(key, '');
      if (pinAsked(data, { scene: true, key: key }, pin)) return;
      note((data && typeof data.error === 'string' && data.error) || model.words.failed, 5000);
      if (status_ === 401) schedule(0);
    });
  }

  el('scenes').addEventListener('click', function (event) {
    var node = event.target;
    while (node && node !== this) {
      if (node.getAttribute && node.getAttribute('data-scene')) {
        runScene(node.getAttribute('data-scene'));
        return;
      }
      node = node.parentNode;
    }
  }, false);

  // --- start --------------------------------------------------------------------

  var inline = null;
  try { inline = JSON.parse(el('basic-model').textContent || 'null'); } catch (e) { inline = null; }
  if (inline && inline.v) {
    take(inline);
    standing();
    schedule((inline.poll_s || 20) * 1000);
  } else {
    poll();
  }

  setInterval(tick, 1000);

  // Back from sleep or another app: the timers were frozen, so ask now.
  // Left for another app or put to sleep: a half-typed PIN does not wait there.
  function wake() { if (document.hidden) pinClose(); else schedule(0); }
  document.addEventListener('visibilitychange', wake, false);
  window.addEventListener('pageshow', function (event) { if (event.persisted) wake(); }, false);
  window.addEventListener('online', wake, false);

  // The same pixels lit for months mark an old LCD too: a small drift.
  setInterval(function () {
    shift = (shift + 1) % SHIFTS.length;
    var move = 'translate(' + SHIFTS[shift][0] + 'px, ' + SHIFTS[shift][1] + 'px)';
    var face = el('face');
    face.style.webkitTransform = move;
    face.style.transform = move;
  }, SHIFT_MS);
})();
