/* The setup screens. flow.js decides which screen and what is on it; this file
 * draws it and sends the person's choices to the computer (API.md). Every word
 * comes from strings.<lang>.json through t(). */
(function (root) {
  'use strict';
  var ns = root.hfSetupUI;
  var flow = ns.flow;
  var doc = root.document;

  var t = null;            // the translator
  var backend = null;      // API.md's eight calls
  var ui = flow.initialUi();
  var server = null;       // the last state heard
  var typed = { name: '', password: '' };
  var showPassword = false;
  var notice = '';         // a one-line problem with the last tap
  var pending = false;     // a request is on its way
  var misses = 0;          // polls in a row with no answer
  var current = { screen: null, signature: '', update: null, cleanup: null };
  var usingKeys = false;   // the last thing touched was a key, not the glass
  var langFixed = false;   // the address names the language (?lang=): the computer's choice is not followed
  var langAsked = '';      // the language last loaded, or being loaded
  var dress = null;        // the mock's way of making every word longer
  var stage, stepLabel, lostBar;

  // --- small builders -----------------------------------------------------------

  function h(tag, attrs, children) {
    var el = doc.createElement(tag), key;
    for (key in attrs || {}) {
      if (!Object.prototype.hasOwnProperty.call(attrs, key)) continue;
      var value = attrs[key];
      if (value == null || value === false) continue;
      if (key === 'class') el.className = value;
      else if (key === 'text') el.textContent = value;
      else if (key.slice(0, 2) === 'on') el.addEventListener(key.slice(2), value);
      else el.setAttribute(key, value === true ? '' : value);
    }
    [].concat(children || []).forEach(function (child) {
      if (child == null || child === false) return;
      el.appendChild(typeof child === 'string' ? doc.createTextNode(child) : child);
    });
    return el;
  }

  var ICONS = {
    back: ['M15 5l-7 7 7 7'],
    check: ['M5 12.5l4.5 4.5L19 7.5'],
    lock: ['M7 11V8a5 5 0 0110 0v3', 'M5.5 11h13v9h-13z'],
    cable: ['M7 3h10v6l-2 3v4H9v-4L7 9z', 'M12 16v5', 'M10 6v1m4-1v1'],
    disk: ['M4 6.5h16v11H4z', 'M7.5 14.5h.01M11 14.5h5.5'],
    wifi: ['M2.5 9.5a14 14 0 0119 0', 'M5.5 13a9.5 9.5 0 0113 0', 'M8.5 16.3a5 5 0 017 0', 'M12 19.5h.01'],
    usb: ['M9 3h6v6H9z', 'M7 9h10v7a5 5 0 01-10 0z', 'M11 5.5h.01M13 5.5h.01'],
    warn: ['M12 4l9.5 16h-19z', 'M12 10v4.5', 'M12 17.5h.01'],
    globe: ['M12 3a9 9 0 100 18 9 9 0 000-18z', 'M3 12h18', 'M12 3c2.6 2.4 3.9 5.4 3.9 9s-1.3 6.6-3.9 9c-2.6-2.4-3.9-5.4-3.9-9S9.4 5.4 12 3z'],
    keys: ['M3 6.5h18v11H3z', 'M6.5 10h.01M9.5 10h.01M12.5 10h.01M15.5 10h.01M18 10h.01M6.5 13.5h.01M17.5 13.5h.01M9.5 13.5h5'],
  };

  function icon(name, cls) {
    var NS = 'http://www.w3.org/2000/svg';
    var svg = doc.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('class', 'icon' + (cls ? ' ' + cls : ''));
    ICONS[name].forEach(function (d) {
      var path = doc.createElementNS(NS, 'path');
      path.setAttribute('d', d);
      svg.appendChild(path);
    });
    return svg;
  }

  function signal(level) {
    var NS = 'http://www.w3.org/2000/svg';
    var svg = doc.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('class', 'signal');
    for (var i = 0; i < 4; i += 1) {
      var bar = doc.createElementNS(NS, 'rect');
      var height = 6 + i * 4;
      bar.setAttribute('x', 2 + i * 5.5);
      bar.setAttribute('y', 21 - height);
      bar.setAttribute('width', 3.5);
      bar.setAttribute('height', height);
      bar.setAttribute('rx', 1);
      if (i < level) bar.setAttribute('class', 'is-on');
      svg.appendChild(bar);
    }
    return svg;
  }

  function button(label, kind, onPress, attrs) {
    var all = { type: 'button', class: 'btn btn--' + kind, onclick: onPress };
    for (var key in attrs || {}) all[key] = attrs[key];
    return h('button', all, [h('span', { text: label })]);
  }

  function backButton() {
    return h('button', {
      type: 'button', class: 'back', 'aria-label': t('common.back'), 'data-focus': 'back',
      onclick: function () { act({ type: 'back' }); },
    }, [icon('back', 'icon--flip')]);
  }

  /** One screen: an optional picture, a title, words, content and buttons. */
  function view(opts) {
    var head = h('div', { class: 'view__head' + (opts.art ? ' view__head--art' : '') }, [
      opts.back ? backButton() : null,
      opts.art || null,
      h('div', { class: 'view__titles' }, [
        h('h1', { text: opts.title, id: 'view-title', tabindex: '-1' }),
        opts.body ? h('p', { class: 'view__lede', text: opts.body }) : null,
      ]),
    ]);
    return h('section', { class: 'view view--' + opts.name + (opts.wide ? ' view--wide' : ''), 'aria-labelledby': 'view-title' }, [
      head,
      opts.content ? h('div', { class: 'view__body' }, opts.content) : null,
      notice ? h('p', { class: 'problem', role: 'alert', text: notice }) : null,
      opts.actions ? h('div', { class: 'view__actions' }, opts.actions) : null,
    ]);
  }

  function art(name, tone) {
    return h('div', { class: 'art' + (tone ? ' art--' + tone : '') }, [icon(name)]);
  }

  // --- talking to the computer ----------------------------------------------------

  function send(call, failText) {
    if (pending) return Promise.resolve();
    pending = true;
    notice = '';
    redraw();
    return Promise.resolve().then(call).then(function () {
      pending = false;
    }, function () {
      pending = false;
      notice = failText || t('common.try_again');
    }).then(poll);
  }

  function poll() {
    return backend.getState().then(function (state) {
      misses = 0;
      server = state;
      followLanguage();
    }, function () {
      misses += 1;
    }).then(render);
  }

  /** Every word and the page's direction, from a translator. */
  function wear(translator) {
    t = dress ? dress(translator) : translator;
    doc.documentElement.lang = t.lang;
    doc.documentElement.dir = new URLSearchParams(root.location.search).get('dir') || t.dir;
    doc.title = t('app.title');
    lostBar.textContent = t('common.lost');
  }

  /** The screens speak the language the computer says was chosen. */
  function followLanguage() {
    var wanted = server && server.locale && server.locale.language;
    if (langFixed || !wanted || typeof wanted !== 'string' || wanted === langAsked) return;
    langAsked = wanted;
    ns.i18n.load(wanted, getJson).then(function (translator) {
      if (langAsked !== wanted) return;
      wear(translator);
      redraw();
    }, function () { /* the words stay as they are */ });
  }

  function act(action) {
    notice = '';
    ui = flow.reduce(ui, action, server);
    render();
  }

  function connect(ssid, password, hidden) {
    return send(function () {
      return backend.connectWifi({ ssid: ssid, password: password, hidden: !!hidden });
    });
  }

  // --- screens ------------------------------------------------------------------

  var screens = {};

  screens.loading = function () {
    return { el: h('section', { class: 'view view--loading' }, [
      h('div', { class: 'spinner', role: 'img', 'aria-label': t('common.starting') }),
    ]) };
  };

  screens.welcome = function (vm) {
    return { el: h('section', { class: 'view view--welcome', 'aria-labelledby': 'view-title' }, [
      h('img', { class: 'lockup', src: 'img/lockup-dark.svg', alt: 'Homeframe' }),
      h('div', { class: 'view__titles' }, [
        h('h1', { text: t('welcome.title'), id: 'view-title', tabindex: '-1' }),
        h('p', { class: 'view__lede', text: t('welcome.body') }),
      ]),
      h('div', { class: 'view__actions' }, [
        button(t('welcome.start'), 'primary', function () { act({ type: 'start' }); }, { 'data-focus': 'go', 'data-autofocus': true }),
      ]),
      vm.language || vm.keyboard ? h('div', { class: 'chips' }, [
        vm.language ? chip('globe', t('locale.language', { name: vm.language }), 'language', function () { act({ type: 'choose-language' }); }) : null,
        vm.keyboard ? chip('keys', t('locale.keyboard', { name: vm.keyboard }), 'keyboard', function () { act({ type: 'choose-keyboard' }); }) : null,
      ]) : null,
    ]) };
  };

  /** A small button with a picture: what is chosen now, and the way to change it. */
  function chip(picture, label, id, onPress) {
    return h('button', { type: 'button', class: 'chip', 'data-focus': id, onclick: onPress }, [
      icon(picture), h('span', { dir: 'auto', text: label }),
    ]);
  }

  /** One of a list, chosen with a tap or with the arrow keys and Enter. */
  function chooser(opts) {
    var rows = opts.vm.choices.map(function (choice) {
      var on = choice.id === opts.vm.selected;
      return h('button', {
        type: 'button', class: 'row row--choice' + (on ? ' is-on' : ''), role: 'radio',
        'aria-checked': on ? 'true' : 'false', 'data-focus': 'choice:' + choice.id, 'data-autofocus': on,
        onclick: function () {
          if (on) { act({ type: 'locale-done' }); return; }
          send(function () { return backend.setLocale(opts.request(choice.id)); }).then(function () {
            if (!notice) act({ type: 'locale-done' });
          });
        },
      }, [
        h('span', { class: 'radio', 'aria-hidden': 'true' }),
        h('span', { class: 'row__name' }, [h('bdi', { text: choice.name })]),
      ]);
    });
    var list = h('div', {
      class: 'list', role: 'radiogroup', 'aria-labelledby': 'view-title',
      onkeydown: function (event) {
        var step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0;
        var at = rows.indexOf(doc.activeElement);
        if (!step || at < 0) return;
        event.preventDefault();
        rows[Math.max(0, Math.min(rows.length - 1, at + step))].focus();
      },
    }, rows);
    // The one chosen now is in sight when the list opens.
    root.setTimeout(function () {
      var now = list.querySelector('.is-on');
      if (now && now.scrollIntoView) now.scrollIntoView({ block: 'nearest' });
    }, 0);
    return { el: view({ name: 'choose', back: true, art: art(opts.picture), title: opts.title, body: opts.body, content: [list] }) };
  }

  screens.language = function (vm) {
    return chooser({
      vm: vm, picture: 'globe', title: t('locale.language.title'),
      request: function (id) { return { language: id }; },
    });
  };

  screens['keyboard-layout'] = function (vm) {
    return chooser({
      vm: vm, picture: 'keys', title: t('locale.keyboard.title'), body: t('locale.keyboard.body'),
      request: function (id) { return { keyboard: id }; },
    });
  };

  screens.cable = function () {
    return { el: view({
      name: 'cable', back: true, art: art('cable', 'ok'),
      title: t('cable.title'), body: t('cable.body'),
      actions: [button(t('common.continue'), 'primary', function () { act({ type: 'network-done' }); }, { 'data-focus': 'go', 'data-autofocus': true })],
    }) };
  };

  function networkRows(vm) {
    if (!vm.networks.length) {
      return [h('p', { class: 'list__empty', text: t(vm.scanning ? 'wifi.scanning' : 'wifi.none') })];
    }
    return vm.networks.map(function (n) {
      var about = t('wifi.signal.' + n.level) + ', ' + t(n.secure ? 'wifi.secure' : 'wifi.open');
      var isNow = vm.connected === n.ssid;
      return h('button', {
        type: 'button', class: 'row', 'data-focus': 'net:' + n.ssid,
        'aria-label': n.ssid + ', ' + about + (isNow ? ', ' + t('wifi.connected_now') : ''),
        onclick: function () {
          act({ type: 'pick-network', ssid: n.ssid, secure: n.secure });
          typed.password = '';
          showPassword = false;
          if (!n.secure) connect(n.ssid, '', false);
        },
      }, [
        h('span', { class: 'row__name', dir: 'auto', text: n.ssid }),
        isNow ? h('span', { class: 'row__note', text: t('wifi.connected_now') }) : null,
        n.secure ? icon('lock', 'row__lock') : null,
        signal(n.level),
      ]);
    });
  }

  screens['wifi-list'] = function (vm) {
    var list = h('div', { class: 'list', role: 'group', 'aria-label': t('wifi.title') }, networkRows(vm));
    var status = h('p', { class: 'status', 'aria-live': 'polite' });
    var problem = h('p', { class: 'problem', role: 'alert' });
    function fill(next) {
      status.textContent = next.scanning && next.networks.length ? t('wifi.scanning') : '';
      status.hidden = !status.textContent;
      problem.textContent = next.error ? t('wifi.failed', { name: next.error.ssid }) : '';
      problem.hidden = !next.error;
    }
    fill(vm);
    var el = view({
      name: 'wifi-list', back: true, title: t('wifi.title'), body: t('wifi.body'),
      content: [problem, list, status],
      actions: [
        button(t('network.skip'), 'quiet', function () { act({ type: 'network-done' }); }, { 'data-focus': 'skip' }),
        button(t('wifi.rescan'), 'plain', function () { send(function () { return backend.scanWifi(); }); }, { 'data-focus': 'rescan' }),
        button(t('wifi.other'), 'plain', function () {
          typed.name = ''; typed.password = ''; showPassword = false;
          act({ type: 'other-network' });
        }, { 'data-focus': 'other' }),
      ],
    });
    return { el: el, update: function (next) {
      var keep = focusId();
      list.textContent = '';
      networkRows(next).forEach(function (row) { list.appendChild(row); });
      fill(next);
      restoreFocus(keep);
    } };
  };

  /** A text field with the keyboard under it. */
  function typing(opts) {
    var input = h('input', {
      class: 'field__input', id: 'field', type: opts.secret && !showPassword ? 'password' : 'text',
      inputmode: 'none', autocomplete: 'off', autocapitalize: 'off', autocorrect: 'off', spellcheck: 'false',
      maxlength: String(opts.max), dir: 'ltr', 'data-focus': 'field', 'data-autofocus': true,
      'aria-describedby': 'field-hint',
    });
    input.value = opts.value;
    var go = button(opts.goLabel, 'primary', submit, { 'data-focus': 'go' });
    var keys = h('div', {});
    function refresh() { go.disabled = pending || !opts.ok(input.value); }
    function submit() { if (opts.ok(input.value) && !pending) opts.onSubmit(input.value); }
    input.addEventListener('input', function () { opts.onChange(input.value); refresh(); });
    input.addEventListener('keydown', function (event) {
      if (event.key === 'Enter') { event.preventDefault(); submit(); }
    });
    var handle = ns.keyboard.mount(keys, input, {
      t: t, max: opts.max, onChange: function (value) { opts.onChange(value); refresh(); },
    });
    refresh();
    var toggle = opts.secret ? h('button', {
      type: 'button', class: 'field__toggle', 'data-focus': 'show', 'aria-pressed': showPassword ? 'true' : 'false',
      onclick: function () {
        // The caret goes back to the field: the next key belongs there.
        showPassword = !showPassword;
        redraw();
        var field = doc.getElementById('field');
        if (field) {
          field.focus({ preventScroll: true });
          try { field.setSelectionRange(field.value.length, field.value.length); } catch (e) { /* not a text field */ }
        }
      },
    }, [h('span', { text: t(showPassword ? 'password.hide' : 'password.show') })]) : null;
    var el = h('section', { class: 'view view--typing', 'aria-labelledby': 'view-title' }, [
      h('div', { class: 'view__head' }, [
        backButton(),
        h('div', { class: 'view__titles' }, [
          h('h1', {}, [h('label', { for: 'field', id: 'view-title', dir: 'auto', text: opts.title })]),
        ]),
      ]),
      h('div', { class: 'typing__row' }, [
        h('div', { class: 'field' }, [input, toggle]),
        go,
      ]),
      h('p', {
        class: opts.problem ? 'problem' : 'hint', id: 'field-hint', role: opts.problem ? 'alert' : null,
        text: opts.problem || opts.hint,
      }),
      keys,
    ]);
    return { el: el, cleanup: handle.destroy };
  }

  screens['wifi-name'] = function () {
    return typing({
      title: t('name.title'), hint: t('name.body'), goLabel: t('name.next'),
      value: typed.name, max: flow.WIFI_NAME_MAX, secret: false,
      ok: function (value) { return value.trim().length > 0; },
      onChange: function (value) { typed.name = value; },
      onSubmit: function (value) {
        typed.name = value;
        typed.password = '';
        act({ type: 'name-network', ssid: value });
      },
    });
  };

  screens['wifi-password'] = function (vm) {
    var problem = vm.error === 'wrong_password' ? t('password.wrong')
      : vm.error ? t('password.failed', { name: vm.ssid }) : notice;
    return typing({
      title: t('password.title', { name: vm.ssid }),
      hint: t(vm.hidden ? 'password.hint_optional' : 'password.hint'),
      problem: problem, goLabel: t('password.connect'),
      value: typed.password, max: flow.WIFI_PASSWORD_MAX, secret: true,
      ok: function (value) { return flow.passwordOk(value, vm.hidden); },
      onChange: function (value) { typed.password = value; },
      onSubmit: function (value) { typed.password = value; connect(vm.ssid, value, vm.hidden); },
    });
  };

  screens['wifi-connecting'] = function (vm) {
    return { el: view({
      name: 'connecting', art: h('div', { class: 'spinner', 'aria-hidden': 'true' }),
      title: t('connecting.title', { name: vm.ssid }), body: t('connecting.body'),
    }) };
  };

  screens['wifi-connected'] = function (vm) {
    return { el: view({
      name: 'connected', back: true, art: art('wifi', 'ok'),
      title: t('connected.title', { name: vm.ssid }), body: t('connected.body'),
      actions: [
        button(t('connected.change'), 'quiet', function () { act({ type: 'choose-network' }); }, { 'data-focus': 'change' }),
        button(t('common.continue'), 'primary', function () { act({ type: 'network-done' }); }, { 'data-focus': 'go', 'data-autofocus': true }),
      ],
    }) };
  };

  screens['no-network'] = function () {
    return { el: view({
      name: 'no-network', back: true, art: art('cable'),
      title: t('nonet.title'), body: t('nonet.body'),
      content: [h('p', { class: 'hint', text: t('nonet.note') })],
      actions: [button(t('network.skip'), 'plain', function () { act({ type: 'network-done' }); }, { 'data-focus': 'skip' })],
    }) };
  };

  function holds(disk) {
    var list = (disk.holds || []).filter(function (code) { return t.has('disk.holds.' + code); });
    return list.length ? list : ['unknown'];
  }

  /** Facts side by side, each keeping its own direction, with a dot between. */
  function facts(list) {
    var out = [];
    list.forEach(function (text, i) {
      if (i) out.push(' · ');
      out.push(h('bdi', { text: text }));
    });
    return out;
  }

  function diskFacts(disk) {
    return h('span', { class: 'disk__facts' }, [
      h('span', { class: 'disk__name', dir: 'auto', text: disk.name || t('step.disk') }),
      h('span', { class: 'disk__about' }, facts([flow.formatSize(disk.size_bytes, t.lang)].concat(holds(disk).map(function (code) {
        return t('disk.holds.' + code);
      })))),
    ]);
  }

  screens['disk-one'] = function (vm) {
    return { el: view({
      name: 'disk', back: true, title: t('disk.one.title'), body: t('disk.one.body'),
      content: [h('div', { class: 'disk disk--only' }, [icon('disk', 'disk__icon'), diskFacts(vm.disk)])],
      actions: [button(t('common.continue'), 'primary', function () { act({ type: 'disk-done' }); }, { 'data-focus': 'go', 'data-autofocus': true })],
    }) };
  };

  screens['disk-many'] = function (vm) {
    var go = button(t('common.continue'), 'primary', function () { act({ type: 'disk-done' }); }, { 'data-focus': 'go' });
    go.disabled = !vm.selected;
    return { el: view({
      name: 'disk', back: true, title: t('disk.many.title'), body: t('disk.many.body'),
      content: [h('div', { class: 'list', role: 'radiogroup', 'aria-labelledby': 'view-title' }, vm.disks.map(function (disk) {
        var on = disk.id === vm.selected;
        return h('button', {
          type: 'button', class: 'disk disk--choice' + (on ? ' is-on' : ''), role: 'radio',
          'aria-checked': on ? 'true' : 'false', 'data-focus': 'disk:' + disk.id,
          onclick: function () { act({ type: 'pick-disk', id: disk.id }); },
        }, [h('span', { class: 'radio', 'aria-hidden': 'true' }), diskFacts(disk)]);
      }))],
      actions: [go],
    }) };
  };

  /** One disk the computer shows but Homeframe may not use, and why not. */
  function seenRow(disk) {
    var why = t.has('disk.why.' + disk.why) ? t('disk.why.' + disk.why) : t('disk.why.other');
    var about = disk.size_bytes > 0 ? [flow.formatSize(disk.size_bytes, t.lang), why] : [why];
    return h('li', { class: 'disk disk--seen' }, [
      h('span', { class: 'disk__facts' }, [
        h('span', { class: 'disk__name', dir: 'auto', text: disk.name || t('step.disk') }),
        h('span', { class: 'disk__about' }, facts(about)),
      ]),
    ]);
  }

  screens['disk-none'] = function (vm) {
    var seen = vm.seen || [];
    return { el: view({
      name: 'disk-none', back: true, art: art('disk', 'alert'),
      title: t('disk.none.title'), body: t('disk.none.body'),
      content: seen.length ? [
        h('p', { class: 'cap', id: 'seen-title', text: t('disk.none.seen') }),
        h('ul', { class: 'list list--seen', 'aria-labelledby': 'seen-title', tabindex: '0' }, seen.map(seenRow)),
      ] : [h('p', { class: 'hint', text: t('disk.none.nothing') })],
      actions: [
        button(t('common.switch_off'), 'plain', function () { send(function () { return backend.powerOff(); }); }, { 'data-focus': 'off' }),
        button(t('disk.rescan'), 'plain', function () { poll(); }, { 'data-focus': 'rescan' }),
      ],
    }) };
  };

  function lostList(disk) {
    var codes = holds(disk);
    if (codes.length === 1 && codes[0] === 'empty') return ['empty'];
    codes = codes.filter(function (code) { return code !== 'empty' && code !== 'files'; });
    if (codes.indexOf('unknown') < 0) codes.push('files');
    return codes;
  }

  screens.confirm = function (vm) {
    var name = vm.disk.name || t('step.disk');
    var go = button(t('confirm.go'), 'danger', function () {
      send(function () { return backend.install({ disk: vm.disk.id, erase: true }); });
    }, { 'data-focus': 'go' });
    go.disabled = !vm.agreed || pending;
    return { el: view({
      name: 'confirm', wide: true, title: t('confirm.title', { name: name }), body: t('confirm.body'),
      content: [
        h('div', { class: 'erased' }, [
          h('p', { class: 'cap', text: t('confirm.lost.title') }),
          h('p', { class: 'erased__disk disk__about' }, facts([name, flow.formatSize(vm.disk.size_bytes, t.lang)])),
          h('ul', {}, lostList(vm.disk).map(function (code) {
            return h('li', { text: t('confirm.lost.' + code) });
          })),
        ]),
        h('button', {
          type: 'button', class: 'agree' + (vm.agreed ? ' is-on' : ''), role: 'checkbox',
          'aria-checked': vm.agreed ? 'true' : 'false', 'data-focus': 'agree',
          onclick: function () { act({ type: 'agree', value: !vm.agreed }); },
        }, [
          h('span', { class: 'tick', 'aria-hidden': 'true' }, [icon('check')]),
          h('span', { dir: 'auto', text: t('confirm.agree', { name: name }) }),
        ]),
      ],
      actions: [
        button(t('confirm.back'), 'plain', function () { act({ type: 'back' }); }, { 'data-focus': 'back2', 'data-autofocus': true }),
        go,
      ],
    }) };
  };

  screens.installing = function (vm) {
    var number = h('p', { class: 'percent', 'aria-hidden': 'true' });
    var fill = h('div', { class: 'bar__fill' });
    var bar = h('div', { class: 'bar', role: 'progressbar', 'aria-label': t('install.progress'), 'aria-valuemin': '0', 'aria-valuemax': '100' }, [fill]);
    var steps = h('ol', { class: 'steps' });
    var built = '';
    function update(next) {
      number.textContent = t('install.percent', { percent: next.percent });
      fill.style.width = next.percent + '%';
      bar.setAttribute('aria-valuenow', String(next.percent));
      var shape = JSON.stringify(next.steps);
      if (shape === built) return;
      built = shape;
      steps.textContent = '';
      next.steps.forEach(function (step) {
        var key = 'install.step.' + step.id;
        steps.appendChild(h('li', { class: 'step is-' + step.status, 'aria-current': step.status === 'now' ? 'step' : null }, [
          h('span', { class: 'step__mark', 'aria-hidden': 'true' }, step.status === 'done' ? [icon('check')] : []),
          h('span', { text: t(t.has(key) ? key : 'install.step.other') }),
        ]));
      });
    }
    update(vm);
    return { el: view({
      name: 'installing', wide: true, title: t('install.title'), body: t('install.body'),
      content: [h('div', { class: 'progress' }, [number, bar]), steps],
    }), update: update };
  };

  screens.done = function (vm) {
    var count = h('p', { class: 'view__lede', 'aria-live': 'off' });
    function update(next) {
      count.textContent = next.restartIn == null ? t('done.waiting')
        : next.restartIn === 0 ? t('done.restarting') : t('done.countdown', { count: next.restartIn });
    }
    update(vm);
    return { el: view({
      name: 'done', art: art('usb', 'ok'), title: t('done.title'),
      content: [h('p', { class: 'big', text: t('done.usb') }), count, h('p', { class: 'hint', text: t('done.next') })],
      actions: [button(t('done.restart'), 'primary', function () { send(function () { return backend.restart(); }); }, { 'data-focus': 'go', 'data-autofocus': true })],
    }), update: update };
  };

  screens.failed = function (vm) {
    return { el: view({
      name: 'failed', wide: true, art: art('warn', 'alert'), title: t('failed.title'),
      body: t(vm.diskChanged ? 'failed.body_changed' : 'failed.body_unchanged'),
      content: vm.log.length ? [
        h('p', { class: 'cap', text: t('failed.log') }),
        h('pre', { class: 'log', dir: 'ltr', tabindex: '0', text: vm.log.join('\n') }),
      ] : null,
      actions: [
        button(t('common.switch_off'), 'plain', function () { send(function () { return backend.powerOff(); }); }, { 'data-focus': 'off' }),
        button(t('failed.retry'), 'primary', function () {
          send(function () { return backend.retry(); }).then(function () { act({ type: 'retry' }); });
        }, { 'data-focus': 'go', 'data-autofocus': true }),
      ],
    }) };
  };

  // --- drawing ------------------------------------------------------------------

  function focusId() {
    var el = doc.activeElement;
    return el && el.getAttribute ? el.getAttribute('data-focus') : null;
  }

  function restoreFocus(id) {
    if (!id) return false;
    var all = stage.querySelectorAll('[data-focus]');
    for (var i = 0; i < all.length; i += 1) {
      if (all[i].getAttribute('data-focus') === id && !all[i].disabled) { all[i].focus(); return true; }
    }
    return false;
  }

  function header(vm) {
    var n = flow.stepNumber(vm.screen);
    stepLabel.hidden = n == null;
    if (n != null) {
      stepLabel.textContent = t('step.label', { n: n, total: 3 }) + ' · ' + t(['step.network', 'step.disk', 'step.install'][n - 1]);
    }
    doc.body.setAttribute('data-screen', vm.screen);
  }

  function redraw() {
    current.signature = '';
    render();
  }

  function render() {
    if (!t) return;
    ui = flow.sync(ui, server);
    var vm = flow.viewModel(ui, server);
    lostBar.hidden = misses < 5;
    var signature = JSON.stringify([vm, showPassword, notice, pending]);
    if (signature === current.signature) return;
    var sameScreen = vm.screen === current.screen;
    if (sameScreen && current.update && current.signature) {
      current.signature = signature;
      current.update(vm);
      return;
    }
    var keep = sameScreen ? focusId() : null;
    var caret = sameScreen && doc.activeElement && doc.activeElement.id === 'field' ? doc.activeElement.selectionStart : null;
    if (current.cleanup) current.cleanup();
    var made = screens[vm.screen](vm);
    current = { screen: vm.screen, signature: signature, update: made.update || null, cleanup: made.cleanup || null };
    stage.textContent = '';
    stage.appendChild(made.el);
    header(vm);
    if (!restoreFocus(keep)) {
      // A finger does not need a ring around the next button; keys do. The
      // text field always takes the caret.
      var first = stage.querySelector(usingKeys ? '[data-autofocus]' : 'input[data-autofocus]') || stage.querySelector('h1');
      if (first) first.focus({ preventScroll: true });
    } else if (caret != null) {
      try { doc.activeElement.setSelectionRange(caret, caret); } catch (e) { /* not a text field */ }
    }
  }

  // --- starting -----------------------------------------------------------------

  function getJson(path) {
    return fetch(path, { cache: 'no-store' }).then(function (response) {
      if (!response.ok) throw new Error('HTTP ' + response.status);
      return response.json();
    });
  }

  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      var s = doc.createElement('script');
      s.src = src;
      s.onload = resolve;
      s.onerror = reject;
      doc.head.appendChild(s);
    });
  }

  function start() {
    var params = new URLSearchParams(root.location.search);
    stage = doc.getElementById('stage');
    stepLabel = doc.getElementById('step');
    lostBar = doc.getElementById('lost');
    doc.addEventListener('keydown', function () { usingKeys = true; }, true);
    doc.addEventListener('pointerdown', function () { usingKeys = false; }, true);
    var mock = params.get('mock');
    var ready = mock != null ? loadScript('mock.js') : Promise.resolve();
    var lang = params.get('lang') || (root.navigator && root.navigator.language) || 'en';
    langFixed = !!params.get('lang');
    return ready.then(function () {
      return ns.i18n.load(lang, getJson);
    }).then(function (translator) {
      langAsked = translator.lang;
      if (mock != null && ns.mock) {
        var demo = ns.mock.create(mock || 'flow', params);
        root.hfSetup = demo.backend;
        if (demo.ui) ui = demo.ui;
        if (demo.typed) typed = demo.typed;
        if (demo.showPassword) showPassword = true;
        if (demo.translate) dress = demo.translate;
      }
      backend = root.hfSetup || ns.createHttpBackend('/api', root.location.hash.slice(1));
      wear(translator);
      render();
      poll();
      root.setInterval(poll, 1000);
    });
  }

  ns.start = start;
  if (doc && doc.getElementById && doc.getElementById('stage')) start();
})(typeof globalThis !== 'undefined' ? globalThis : this);
