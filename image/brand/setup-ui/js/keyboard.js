/* The keyboard on the screen: a wall has none.
 *
 * Two halves. The model is plain data and two pure functions (press, edit),
 * which is what the tests exercise. The view builds the keys and types into a
 * real <input>, so a keyboard plugged into the computer works the same way.
 * Every printable ASCII character can be typed: a Wi-Fi password may hold any. */
(function (root) {
  'use strict';
  var ns = (root.hfSetupUI = root.hfSetupUI || {});

  // Rows of keys. One character is a key that types it; a word is a command.
  var LAYERS = {
    letters: [
      ['q', 'w', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p'],
      ['a', 's', 'd', 'f', 'g', 'h', 'j', 'k', 'l'],
      ['shift', 'z', 'x', 'c', 'v', 'b', 'n', 'm', 'backspace'],
      ['numbers', 'space', '.'],
    ],
    numbers: [
      ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0'],
      ['-', '/', ':', ';', '(', ')', '$', '&', '@', '"'],
      ['symbols', '.', ',', '?', '!', "'", 'backspace'],
      ['letters', 'space', '_'],
    ],
    symbols: [
      ['[', ']', '{', '}', '#', '%', '^', '*', '+', '='],
      ['_', '\\', '|', '~', '<', '>', '`', '-', '@', '.'],
      ['numbers', ',', '?', '!', "'", '"', 'backspace'],
      ['letters', 'space', '/'],
    ],
  };
  var COMMANDS = ['shift', 'backspace', 'numbers', 'symbols', 'letters', 'space'];

  function isCommand(key) {
    return COMMANDS.indexOf(key) >= 0;
  }

  /** shift: 'off', 'once' (the next letter only) or 'lock'. */
  function initialState() {
    return { layer: 'letters', shift: 'off' };
  }

  /** What a key shows and types in this state. */
  function keyText(state, key) {
    if (isCommand(key)) return key === 'space' ? ' ' : '';
    return state.layer === 'letters' && state.shift !== 'off' ? key.toUpperCase() : key;
  }

  /**
   * One key press. Returns the next state and what to do to the text:
   * {type: 'insert', text}, {type: 'backspace'} or null.
   */
  function press(state, key) {
    switch (key) {
      case 'shift': {
        var next = state.shift === 'off' ? 'once' : state.shift === 'once' ? 'lock' : 'off';
        return { state: { layer: state.layer, shift: next }, action: null };
      }
      case 'letters':
      case 'numbers':
      case 'symbols':
        return { state: { layer: key, shift: 'off' }, action: null };
      case 'backspace':
        return { state: state, action: { type: 'backspace' } };
      default: {
        var text = keyText(state, key);
        var after = state.shift === 'once' ? { layer: state.layer, shift: 'off' } : state;
        return { state: after, action: { type: 'insert', text: text } };
      }
    }
  }

  /**
   * Applies an action to `value` with the selection [start, end). Returns the
   * new value and where the caret goes. `max` caps the length (0: no cap).
   */
  function edit(value, start, end, action, max) {
    value = String(value);
    if (start == null || start > value.length) start = value.length;
    if (end == null || end < start) end = start;
    if (!action) return { value: value, caret: end };
    if (action.type === 'backspace') {
      if (start !== end) return { value: value.slice(0, start) + value.slice(end), caret: start };
      if (start === 0) return { value: value, caret: 0 };
      // A whole character, not half of one outside the basic plane.
      var cut = start - 1;
      var low = value.charCodeAt(cut);
      if (cut > 0 && low >= 0xdc00 && low <= 0xdfff) cut -= 1;
      return { value: value.slice(0, cut) + value.slice(start), caret: cut };
    }
    var text = action.text;
    var room = max ? max - (value.length - (end - start)) : text.length;
    if (room <= 0) return { value: value, caret: end };
    text = text.slice(0, room);
    return { value: value.slice(0, start) + text + value.slice(end), caret: start + text.length };
  }

  var ICONS = {
    shift: 'M12 4 3.5 13H8v7h8v-7h4.5z',
    backspace: 'M8.5 5H21v14H8.5L2 12zM12 9l6 6m0-6-6 6',
  };

  function icon(name, filled) {
    var NS = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('class', 'kb__icon');
    var path = document.createElementNS(NS, 'path');
    path.setAttribute('d', ICONS[name]);
    path.setAttribute('fill', filled ? 'currentColor' : 'none');
    path.setAttribute('stroke', 'currentColor');
    path.setAttribute('stroke-width', '1.8');
    path.setAttribute('stroke-linejoin', 'round');
    path.setAttribute('stroke-linecap', 'round');
    svg.appendChild(path);
    return svg;
  }

  /**
   * Builds the keyboard into `box`, typing into `input`.
   *   t         the translator (key names for screen readers)
   *   max       the longest text allowed (0: any)
   *   onChange  called after the text changes
   * Returns {destroy()}.
   */
  function mount(box, input, opts) {
    opts = opts || {};
    var t = opts.t || function (k) { return k; };
    var state = initialState();
    var repeat = null;
    var pointerActed = false;

    function act(key) {
      var result = press(state, key);
      var redraw = result.state.layer !== state.layer || result.state.shift !== state.shift;
      state = result.state;
      if (result.action) {
        var out = edit(input.value, input.selectionStart, input.selectionEnd, result.action, opts.max || 0);
        if (out.value !== input.value) {
          input.value = out.value;
          if (opts.onChange) opts.onChange(out.value);
        }
        try { input.setSelectionRange(out.caret, out.caret); } catch (e) { /* not a text field */ }
      }
      if (redraw) draw();
    }

    function stopRepeat() {
      if (repeat) { clearTimeout(repeat.wait); clearInterval(repeat.every); repeat = null; }
    }

    function label(key) {
      if (key === 'shift') return t(state.shift === 'lock' ? 'keyboard.shift_locked' : 'keyboard.shift');
      if (key === 'backspace') return t('keyboard.backspace');
      if (key === 'space') return t('keyboard.space');
      if (key === 'numbers') return t('keyboard.to_numbers');
      if (key === 'symbols') return t('keyboard.to_symbols');
      if (key === 'letters') return t('keyboard.to_letters');
      return null;
    }

    function face(key) {
      if (key === 'shift') return icon('shift', state.shift !== 'off');
      if (key === 'backspace') return icon('backspace', false);
      if (key === 'numbers') return document.createTextNode('123');
      if (key === 'symbols') return document.createTextNode('#+=');
      if (key === 'letters') return document.createTextNode('abc');
      if (key === 'space') return document.createTextNode('');
      return document.createTextNode(keyText(state, key));
    }

    function draw() {
      var focused = document.activeElement && box.contains(document.activeElement)
        ? document.activeElement.getAttribute('data-key') : null;
      box.textContent = '';
      box.setAttribute('data-layer', state.layer);
      LAYERS[state.layer].forEach(function (row, index) {
        var line = document.createElement('div');
        line.className = 'kb__row kb__row--' + (index + 1);
        row.forEach(function (key) {
          var button = document.createElement('button');
          button.type = 'button';
          button.className = 'kb__key' + (isCommand(key) ? ' kb__key--' + key : '');
          button.setAttribute('data-key', key);
          var name = label(key);
          if (name) button.setAttribute('aria-label', name);
          if (key === 'shift') {
            button.setAttribute('aria-pressed', state.shift === 'off' ? 'false' : 'true');
            if (state.shift === 'lock') button.className += ' is-locked';
          }
          var cap = document.createElement('span');
          cap.className = 'kb__cap';
          cap.appendChild(face(key));
          button.appendChild(cap);
          line.appendChild(button);
        });
        box.appendChild(line);
      });
      if (focused) {
        var keys = box.querySelectorAll('[data-key]');
        for (var i = 0; i < keys.length; i += 1) {
          if (keys[i].getAttribute('data-key') === focused) { keys[i].focus(); break; }
        }
      }
    }

    function keyOf(event) {
      var el = event.target && event.target.closest ? event.target.closest('[data-key]') : null;
      return el && box.contains(el) ? el.getAttribute('data-key') : null;
    }

    function onPointerDown(event) {
      var key = keyOf(event);
      if (!key) return;
      // The text field keeps the caret; a finger on a key must not take it.
      event.preventDefault();
      pointerActed = true;
      act(key);
      if (key === 'backspace') {
        stopRepeat();
        repeat = { wait: setTimeout(function () {
          repeat.every = setInterval(function () { act('backspace'); }, 70);
        }, 450), every: null };
      }
    }

    function onClick(event) {
      // A finger or mouse already typed on the way down; this is the keyboard
      // user's Enter or Space on a focused key.
      if (pointerActed) { pointerActed = false; return; }
      var key = keyOf(event);
      if (key) act(key);
    }

    box.classList.add('kb');
    box.setAttribute('dir', 'ltr');
    box.setAttribute('role', 'group');
    box.setAttribute('aria-label', t('keyboard.label'));
    box.addEventListener('pointerdown', onPointerDown);
    box.addEventListener('click', onClick);
    ['pointerup', 'pointercancel', 'pointerleave'].forEach(function (name) {
      box.addEventListener(name, stopRepeat);
    });
    draw();

    return {
      destroy: function () {
        stopRepeat();
        box.removeEventListener('pointerdown', onPointerDown);
        box.removeEventListener('click', onClick);
        box.textContent = '';
      },
    };
  }

  ns.keyboard = {
    LAYERS: LAYERS, initialState: initialState, keyText: keyText, press: press, edit: edit, mount: mount,
  };
})(typeof globalThis !== 'undefined' ? globalThis : this);
