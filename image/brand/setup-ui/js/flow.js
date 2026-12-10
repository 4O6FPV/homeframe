/* Which screen, and what is on it: pure functions of what the person has done
 * here (ui) and what the computer reports (the state in API.md). Nothing in
 * this file touches the page, so every screen can be reasoned about and tested
 * as data. */
(function (root) {
  'use strict';
  var ns = (root.hfSetupUI = root.hfSetupUI || {});

  var WIFI_PASSWORD_MIN = 8;
  var WIFI_PASSWORD_MAX = 63;
  var WIFI_NAME_MAX = 32;

  function initialUi() {
    return {
      step: 'welcome',                     // welcome | language | keyboard | network | disk | confirm
      net: { mode: null, ssid: '', hidden: false }, // mode: null | 'list' | 'name' | 'password'
      disk: null,                          // the chosen disk's id
      agreed: false,                       // ticked "erase everything"
    };
  }

  function assign(base, changes) {
    var out = {}, key;
    for (key in base) if (Object.prototype.hasOwnProperty.call(base, key)) out[key] = base[key];
    for (key in changes) if (Object.prototype.hasOwnProperty.call(changes, key)) out[key] = changes[key];
    return out;
  }

  function wifiOf(server) {
    var net = (server && server.network) || {};
    var wifi = net.wifi || {};
    return {
      cable: !!net.cable,
      available: !!wifi.available,
      scanning: !!wifi.scanning,
      networks: wifi.networks || [],
      connecting: wifi.connecting || null,
      connected: wifi.connected || null,
      error: wifi.error || null,
    };
  }

  /**
   * The languages the screens carry and the layouts of a plugged-in keyboard,
   * with the one chosen of each. A list of one is no choice: nothing is offered.
   */
  function localeOf(server) {
    var locale = (server && server.locale) || {};
    function list(items) {
      return (items || []).filter(function (c) { return c && c.id && c.name; })
        .map(function (c) { return { id: String(c.id), name: String(c.name) }; });
    }
    function chosen(items, id) {
      var hit = items.filter(function (c) { return c.id === id; })[0];
      return items.length > 1 && hit ? hit : null;
    }
    var languages = list(locale.languages), keyboards = list(locale.keyboards);
    return {
      languages: languages, language: chosen(languages, locale.language),
      keyboards: keyboards, keyboard: chosen(keyboards, locale.keyboard),
    };
  }

  /** The disks the computer shows but may not be installed on, each with why. */
  function seenDisks(server) {
    return ((server && server.disks_seen) || []).filter(function (d) { return d && d.why; }).slice(0, 8)
      .map(function (d) { return { name: d.name || '', size_bytes: d.size_bytes || 0, why: String(d.why) }; });
  }

  function usableDisks(server) {
    return ((server && server.disks) || []).filter(function (d) { return d && d.id; });
  }

  /** 0 to 4 bars from a 0 to 100 signal. */
  function signalLevel(signal) {
    var n = Number(signal) || 0;
    if (n >= 75) return 4;
    if (n >= 50) return 3;
    if (n >= 25) return 2;
    return n > 0 ? 1 : 0;
  }

  /**
   * Strongest first, one row per name. Ordered by bars, then name, so a
   * network whose signal wobbles a little does not jump under a finger.
   */
  function sortNetworks(networks) {
    var best = {};
    (networks || []).forEach(function (n) {
      if (!n || !n.ssid) return;
      if (!best[n.ssid] || (Number(n.signal) || 0) > (Number(best[n.ssid].signal) || 0)) best[n.ssid] = n;
    });
    return Object.keys(best).map(function (k) { return best[k]; }).sort(function (a, b) {
      return signalLevel(b.signal) - signalLevel(a.signal) || (a.ssid < b.ssid ? -1 : a.ssid > b.ssid ? 1 : 0);
    });
  }

  /** A disk's size as the box it came in says it: 250 GB, 1 TB. */
  function formatSize(bytes, lang) {
    var n = Number(bytes) || 0;
    var units = ['MB', 'GB', 'TB'];
    var value = n / 1e6, unit = 0;
    while (value >= 999.5 && unit < units.length - 1) { value /= 1000; unit += 1; }
    var digits = value < 10 && unit > 0 ? 1 : 0;
    var text;
    try {
      text = new Intl.NumberFormat(lang || 'en', { maximumFractionDigits: digits }).format(value);
    } catch (e) {
      text = String(Math.round(value * Math.pow(10, digits)) / Math.pow(10, digits));
    }
    return text + ' ' + units[unit];
  }

  /** Whether the typed password can be sent. A hidden network may have none. */
  function passwordOk(password, optional) {
    var n = String(password || '').length;
    if (n === 0) return !!optional;
    return n >= WIFI_PASSWORD_MIN && n <= WIFI_PASSWORD_MAX;
  }

  function networkView(ui, server) {
    var w = wifiOf(server);
    if (ui.net.mode === 'name') return { screen: 'wifi-name' };
    if (w.connecting) return { screen: 'wifi-connecting', ssid: w.connecting };
    if (ui.net.mode === 'password') {
      var mine = w.error && w.error.ssid === ui.net.ssid ? w.error.reason || 'failed' : null;
      return { screen: 'wifi-password', ssid: ui.net.ssid, hidden: !!ui.net.hidden, error: mine };
    }
    var choosing = ui.net.mode === 'list' && w.available;
    if (w.cable && !choosing) return { screen: 'cable' };
    if (w.connected && !choosing) return { screen: 'wifi-connected', ssid: w.connected };
    if (!w.available) return { screen: 'no-network' };
    return {
      screen: 'wifi-list',
      networks: sortNetworks(w.networks).map(function (n) {
        return { ssid: n.ssid, secure: n.secure !== false, level: signalLevel(n.signal) };
      }),
      scanning: w.scanning,
      connected: w.connected,
      error: w.error ? { ssid: w.error.ssid, reason: w.error.reason || 'failed' } : null,
    };
  }

  function installView(server) {
    var install = server.install || {};
    var steps = install.steps || [];
    var at = steps.indexOf(install.step);
    var percent = Math.max(0, Math.min(100, Math.round(Number(install.percent) || 0)));
    return {
      screen: 'installing',
      percent: percent,
      steps: steps.map(function (id, i) {
        return { id: id, status: at < 0 ? 'todo' : i < at ? 'done' : i === at ? 'now' : 'todo' };
      }),
    };
  }

  /** The screen to show and its content. `server` is null until first heard from. */
  function viewModel(ui, server) {
    if (!server) return { screen: 'loading' };
    if (server.phase === 'installing') return installView(server);
    if (server.phase === 'done') {
      var left = server.done && server.done.restart_in;
      return { screen: 'done', restartIn: typeof left === 'number' ? Math.max(0, Math.ceil(left)) : null };
    }
    if (server.phase === 'failed') {
      var failure = server.failure || {};
      return {
        screen: 'failed',
        log: (failure.log || []).slice(-8),
        diskChanged: failure.disk_changed !== false,
      };
    }
    if (ui.step === 'network') return networkView(ui, server);
    var locale = localeOf(server);
    if (ui.step === 'language' && locale.language) {
      return { screen: 'language', choices: locale.languages, selected: locale.language.id };
    }
    if (ui.step === 'keyboard' && locale.keyboard) {
      return { screen: 'keyboard-layout', choices: locale.keyboards, selected: locale.keyboard.id };
    }
    var disks = usableDisks(server);
    if (ui.step === 'confirm') {
      var chosen = disks.filter(function (d) { return d.id === ui.disk; })[0];
      if (chosen) return { screen: 'confirm', disk: chosen, agreed: !!ui.agreed };
    }
    if (ui.step === 'disk' || ui.step === 'confirm') {
      if (disks.length === 0) return { screen: 'disk-none', seen: seenDisks(server) };
      if (disks.length === 1) return { screen: 'disk-one', disk: disks[0] };
      var known = disks.some(function (d) { return d.id === ui.disk; });
      return { screen: 'disk-many', disks: disks, selected: known ? ui.disk : null };
    }
    return {
      screen: 'welcome',
      language: locale.language ? locale.language.name : null,
      keyboard: locale.keyboard ? locale.keyboard.name : null,
    };
  }

  /** 1 to 3 while choosing, null outside the numbered steps. */
  function stepNumber(screen) {
    if (screen === 'welcome' || screen === 'loading' || screen === 'done' || screen === 'failed') return null;
    if (screen === 'language' || screen === 'keyboard-layout') return null;
    if (screen === 'installing') return 3;
    if (screen.indexOf('disk') === 0 || screen === 'confirm') return 2;
    return 1;
  }

  /** What a tap does to `ui`. Sending anything to the computer is the page's job. */
  function reduce(ui, action, server) {
    switch (action.type) {
      case 'start':
        return assign(ui, { step: 'network' });
      case 'choose-language':
        return assign(ui, { step: 'language' });
      case 'choose-keyboard':
        return assign(ui, { step: 'keyboard' });
      case 'locale-done':
        return ui.step === 'language' || ui.step === 'keyboard' ? assign(ui, { step: 'welcome' }) : ui;
      case 'back':
        if (ui.step === 'language' || ui.step === 'keyboard') return assign(ui, { step: 'welcome' });
        if (ui.step === 'confirm') return assign(ui, { step: 'disk', agreed: false });
        if (ui.step === 'disk') return assign(ui, { step: 'network' });
        if (ui.step === 'network' && ui.net.mode === 'password' && ui.net.hidden) {
          return assign(ui, { net: assign(ui.net, { mode: 'name' }) });
        }
        if (ui.step === 'network' && ui.net.mode) return assign(ui, { net: { mode: null, ssid: '', hidden: false } });
        if (ui.step === 'network') return assign(ui, { step: 'welcome' });
        return ui;
      case 'choose-network':
        return assign(ui, { net: { mode: 'list', ssid: '', hidden: false } });
      case 'retry':
        return assign(ui, { step: 'disk', agreed: false });
      case 'pick-network':
        return assign(ui, { net: { mode: action.secure ? 'password' : null, ssid: action.ssid, hidden: false } });
      case 'other-network':
        return assign(ui, { net: { mode: 'name', ssid: ui.net.hidden ? ui.net.ssid : '', hidden: true } });
      case 'name-network':
        return assign(ui, { net: { mode: 'password', ssid: action.ssid, hidden: true } });
      case 'network-done':
        return assign(ui, { step: 'disk', net: { mode: null, ssid: '', hidden: false } });
      case 'pick-disk':
        return assign(ui, { disk: action.id, agreed: false });
      case 'disk-done': {
        var disks = usableDisks(server);
        var id = disks.length === 1 ? disks[0].id : ui.disk;
        var ok = disks.some(function (d) { return d.id === id; });
        return ok ? assign(ui, { step: 'confirm', disk: id, agreed: false }) : ui;
      }
      case 'agree':
        return assign(ui, { agreed: !!action.value });
      default:
        return ui;
    }
  }

  /**
   * Follows the computer: once the network being typed for is connected, the
   * password screen has done its job.
   */
  function sync(ui, server) {
    var w = wifiOf(server);
    if (ui.step === 'network' && ui.net.mode === 'password' && !w.connecting && w.connected === ui.net.ssid) {
      return assign(ui, { net: { mode: null, ssid: '', hidden: false } });
    }
    return ui;
  }

  ns.flow = {
    WIFI_PASSWORD_MIN: WIFI_PASSWORD_MIN, WIFI_PASSWORD_MAX: WIFI_PASSWORD_MAX, WIFI_NAME_MAX: WIFI_NAME_MAX,
    initialUi: initialUi, viewModel: viewModel, reduce: reduce, sync: sync, stepNumber: stepNumber,
    signalLevel: signalLevel, sortNetworks: sortNetworks, formatSize: formatSize, passwordOk: passwordOk,
  };
})(typeof globalThis !== 'undefined' ? globalThis : this);
