/* A stand-in for the computer, so every screen opens in a browser with no
 * installer behind it:
 *
 *   index.html?mock=flow          the whole flow, clickable, with made-up timing
 *   index.html?mock=<state>       one screen, held still (the list is STATES below)
 *   &dir=rtl  &lang=xx  &long=1   right-to-left, another catalog (held: the
 *                                 language chosen on the screen is not followed), longer words
 *
 * In the flow, the password "wrongpass" is refused and any other is accepted.
 * Every name here is invented. The live image does not need this file. */
(function (root) {
  'use strict';
  var ns = (root.hfSetupUI = root.hfSetupUI || {});

  var NETWORKS = [
    { ssid: 'Example Home', signal: 88, secure: true },
    { ssid: 'Example Home Guest', signal: 71, secure: false },
    { ssid: 'Sample Network 5G', signal: 64, secure: true },
    { ssid: 'Demo Printer Setup', signal: 47, secure: false },
    { ssid: 'A Made Up Network Name 32 Chars!', signal: 33, secure: true },
    { ssid: 'Test Cafe', signal: 12, secure: true },
  ];
  var DISK_A = { id: 'disk-a', name: 'Example SSD', size_bytes: 256060514304, holds: ['windows', 'files'] };
  var DISK_B = { id: 'disk-b', name: 'Sample Drive', size_bytes: 1000204886016, holds: ['files'] };
  var DISK_C = { id: 'disk-c', name: 'Demo Flash Module', size_bytes: 64023257088, holds: ['empty'] };
  var STEPS = ['erase', 'copy', 'settings', 'finish'];
  var LANGUAGES = [{ id: 'en', name: 'English' }, { id: 'ar', name: 'العربية' }];
  var KEYBOARDS = [
    { id: 'us', name: 'English (US)' }, { id: 'gb', name: 'English (UK)' }, { id: 'cz', name: 'Čeština' }, { id: 'de', name: 'Deutsch' },
    { id: 'es', name: 'Español' }, { id: 'fr', name: 'Français' }, { id: 'it', name: 'Italiano' },
    { id: 'pt', name: 'Português' }, { id: 'se', name: 'Svenska' }, { id: 'tr', name: 'Türkçe' },
  ];
  var LOG = [
    'copy: 1840 of 4212 files',
    'copy: write error on the disk (input/output error)',
    'copy: stopped after 3 tries',
    'install stopped at step 2 of 4',
  ];

  function base() {
    return {
      phase: 'setup',
      network: { cable: false, wifi: { available: true, scanning: false, networks: NETWORKS.slice(), connecting: null, connected: null, error: null } },
      disks: [DISK_A],
      install: { steps: STEPS.slice(), step: 'erase', percent: 0 },
      done: null,
      failure: null,
      locale: { language: 'en', languages: LANGUAGES.slice(), keyboard: 'us', keyboards: KEYBOARDS.slice() },
    };
  }

  function wifi(change) {
    var s = base();
    for (var key in change) s.network.wifi[key] = change[key];
    return s;
  }

  function uiAt(step, net, more) {
    var ui = ns.flow.initialUi();
    ui.step = step;
    if (net) ui.net = net;
    for (var key in more || {}) ui[key] = more[key];
    return ui;
  }

  var PASSWORD = { mode: 'password', ssid: 'Example Home', hidden: false };

  /** name -> {server, ui, typed, showPassword} */
  var STATES = {
    'welcome': function () { return { server: base(), ui: uiAt('welcome') }; },
    'language': function () { return { server: base(), ui: uiAt('language') }; },
    'keyboard-layout': function () {
      var s = base(); s.locale.keyboard = 'de';
      return { server: s, ui: uiAt('keyboard') };
    },
    'network-cable': function () { var s = base(); s.network.cable = true; return { server: s, ui: uiAt('network') }; },
    'wifi-list': function () { return { server: base(), ui: uiAt('network') }; },
    'wifi-scanning': function () { return { server: wifi({ scanning: true, networks: [] }), ui: uiAt('network') }; },
    'wifi-empty': function () { return { server: wifi({ networks: [] }), ui: uiAt('network') }; },
    'wifi-failed': function () {
      return { server: wifi({ error: { ssid: 'Example Home Guest', reason: 'failed' } }), ui: uiAt('network') };
    },
    'wifi-password': function () { return { server: base(), ui: uiAt('network', PASSWORD) }; },
    'wifi-password-shown': function () {
      return { server: base(), ui: uiAt('network', PASSWORD), typed: { name: '', password: 'not-a-real-password' }, showPassword: true };
    },
    'wifi-wrong-password': function () {
      return {
        server: wifi({ error: { ssid: 'Example Home', reason: 'wrong_password' } }),
        ui: uiAt('network', PASSWORD), typed: { name: '', password: 'wrongpass' },
      };
    },
    'wifi-hidden': function () {
      return { server: base(), ui: uiAt('network', { mode: 'name', ssid: '', hidden: true }), typed: { name: 'Example Hid', password: '' } };
    },
    'wifi-hidden-password': function () {
      return { server: base(), ui: uiAt('network', { mode: 'password', ssid: 'Example Hidden', hidden: true }) };
    },
    'wifi-connecting': function () { return { server: wifi({ connecting: 'Example Home' }), ui: uiAt('network', PASSWORD) }; },
    'wifi-connected': function () { return { server: wifi({ connected: 'Example Home' }), ui: uiAt('network') }; },
    'no-network': function () { return { server: wifi({ available: false, networks: [] }), ui: uiAt('network') }; },
    'disk-one': function () { return { server: base(), ui: uiAt('disk') }; },
    'disk-many': function () {
      var s = base(); s.disks = [DISK_A, DISK_B, DISK_C];
      return { server: s, ui: uiAt('disk', null, { disk: 'disk-b' }) };
    },
    'disk-none': function () {
      var s = base(); s.disks = [];
      s.disks_seen = [
        { name: 'Example Flash Drive', size_bytes: 30943995904, why: 'medium' },
        { name: 'Sample Portable SSD', size_bytes: 1000204886016, why: 'usb' },
        { name: 'Demo Flash Module', size_bytes: 4001366016, why: 'small' },
      ];
      return { server: s, ui: uiAt('disk') };
    },
    'disk-none-empty': function () { var s = base(); s.disks = []; return { server: s, ui: uiAt('disk') }; },
    'confirm-erase': function () { return { server: base(), ui: uiAt('confirm', null, { disk: 'disk-a' }) }; },
    'confirm-erase-agreed': function () { return { server: base(), ui: uiAt('confirm', null, { disk: 'disk-a', agreed: true }) }; },
    'installing': function () {
      var s = base(); s.phase = 'installing'; s.install = { steps: STEPS.slice(), step: 'copy', percent: 42 };
      return { server: s };
    },
    'installing-start': function () { var s = base(); s.phase = 'installing'; return { server: s }; },
    'done': function () { var s = base(); s.phase = 'done'; s.done = { restart_in: 10 }; return { server: s }; },
    'done-waiting': function () { var s = base(); s.phase = 'done'; s.done = { restart_in: null }; return { server: s }; },
    'failed': function () {
      var s = base(); s.phase = 'failed'; s.failure = { step: 'copy', disk_changed: true, log: LOG.slice() };
      return { server: s };
    },
    'failed-early': function () {
      var s = base(); s.phase = 'failed';
      s.failure = { step: 'erase', disk_changed: false, log: ['erase: the disk did not answer', 'install stopped at step 1 of 4'] };
      return { server: s };
    },
    'lost-contact': function () { return { server: base(), ui: uiAt('network'), dead: true }; },
  };

  var BY_NAME = new Map(Object.keys(STATES).map(function (key) { return [key, STATES[key]]; }));

  function copy(value) { return JSON.parse(JSON.stringify(value)); }

  /** Longer words, to see what a wordier language does to the layout. */
  function longer(t) {
    function wrapped(key, vars) {
      var text = t(key, vars);
      if (key.indexOf('keyboard.') === 0 || key === 'install.percent') return text;
      var pad = ' ' + text.split(' ').slice(0, Math.max(1, Math.ceil(text.split(' ').length * 0.4))).join(' ').toLowerCase();
      return text + pad.replace(/[.…?:]+$/, '');
    }
    wrapped.lang = t.lang; wrapped.dir = t.dir; wrapped.has = t.has;
    return wrapped;
  }

  function create(name, params) {
    // `name` comes from the page's address: looked up in a Map, it can only
    // find one of the states above, never something an object inherits.
    // Called only when what was found is a function.
    var state = name === 'flow' ? undefined : BY_NAME.get(name);
    var live = typeof state !== 'function';
    var made = typeof state === 'function' ? state() : { server: base() };
    var server = made.server;
    var answered = false;
    var timers = [];

    function later(ms, fn) { timers.push(root.setTimeout(fn, ms)); }
    function ok() { return Promise.resolve(null); }

    function runInstall() {
      server.phase = 'installing';
      server.install = { steps: STEPS.slice(), step: 'erase', percent: 0 };
      var tick = root.setInterval(function () {
        var p = server.install.percent + 2;
        server.install.percent = Math.min(100, p);
        server.install.step = p < 8 ? 'erase' : p < 80 ? 'copy' : p < 92 ? 'settings' : 'finish';
        if (p >= 100) {
          root.clearInterval(tick);
          server.phase = 'done';
          server.done = { restart_in: 10 };
          var count = root.setInterval(function () {
            if (server.phase !== 'done' || server.done.restart_in <= 0) { root.clearInterval(count); return; }
            server.done.restart_in -= 1;
          }, 1000);
        }
      }, 300);
    }

    var backend = {
      getState: function () {
        // A held screen answers once, then goes quiet when it is the "lost" demo.
        if (made.dead && answered) return Promise.reject(new Error('mock: no answer'));
        answered = true;
        return Promise.resolve(copy(server));
      },
      setLocale: function (request) {
        var locale = server.locale;
        function known(list, id) { return list.some(function (c) { return c.id === id; }); }
        if (request && known(locale.languages, request.language)) locale.language = request.language;
        if (request && known(locale.keyboards, request.keyboard)) locale.keyboard = request.keyboard;
        return ok();
      },
      scanWifi: function () {
        server.network.wifi.scanning = true;
        later(live ? 1500 : 600, function () { server.network.wifi.scanning = false; });
        return ok();
      },
      connectWifi: function (request) {
        var w = server.network.wifi;
        w.error = null;
        w.connecting = request.ssid;
        later(live ? 2200 : 900, function () {
          w.connecting = null;
          if (request.password === 'wrongpass') w.error = { ssid: request.ssid, reason: 'wrong_password' };
          else w.connected = request.ssid;
        });
        return ok();
      },
      install: function (request) {
        if (!request || !request.erase) return Promise.reject(new Error('mock: erase not confirmed'));
        runInstall();
        return ok();
      },
      retry: function () { server.phase = 'setup'; server.failure = null; return ok(); },
      restart: function () { if (server.done) server.done.restart_in = 0; return ok(); },
      powerOff: function () { return ok(); },
    };

    return {
      backend: backend,
      ui: made.ui || null,
      typed: made.typed || null,
      showPassword: !!made.showPassword,
      translate: params && params.get('long') ? longer : null,
    };
  }

  ns.mock = { STATES: Object.keys(STATES), create: create };
})(typeof globalThis !== 'undefined' ? globalThis : this);
