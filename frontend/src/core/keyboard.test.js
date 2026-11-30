/**
 * The on-screen keyboard — FR-P-1.
 *
 * Most of what makes a virtual keyboard usable rather than infuriating is
 * invisible: it must not steal focus, shift must be one-shot, backspace must
 * respect the caret, and Enter must mean submit rather than a newline in a
 * search box. Each of those is a specific bug someone has shipped, so each has
 * a test.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  attachAutoKeyboard,
  closeKeyboard,
  isKeyboardOpen,
  openKeyboard,
  openKeyboardFor,
} from './keyboard.js';

const keyboard = () => document.querySelector('.hd-kbd');
const keys = () => [...document.querySelectorAll('.hd-kbd__key')];
const keyLabelled = (label) =>
  keys().find((key) => key.getAttribute('aria-label') === label
    || key.textContent.trim() === label);

/** Press a key the way a finger does — pointerdown, not click. */
function tap(element) {
  const event = new MouseEvent('pointerdown', { bubbles: true, cancelable: true });
  element.dispatchEvent(event);
  return event;
}

function field({ value = '', type = 'text' } = {}) {
  const input = document.createElement('input');
  input.type = type;
  input.value = value;
  document.body.append(input);
  // Only text-like inputs have a selection; a checkbox throws.
  if (type === 'text') input.setSelectionRange(value.length, value.length);
  return input;
}

/** The shift key, whichever of its two labels it is currently wearing. */
const shiftKey = () =>
  keys().find((key) =>
    ['Shift', 'Caps lock on'].includes(key.getAttribute('aria-label')));

/** Auto-keyboard listeners live on `document` and would otherwise accumulate. */
let detachAuto = null;
const autoKeyboard = () => {
  detachAuto = attachAutoKeyboard(document);
};

beforeEach(() => {
  detachAuto?.();
  detachAuto = null;
  closeKeyboard();
  document.body.replaceChildren();
  vi.stubGlobal('requestAnimationFrame', (fn) => fn());
});

describe('layout', () => {
  it('opens with a full letter layout and the number row', () => {
    openKeyboard({ onText: () => {} });
    expect(keyboard()).not.toBeNull();
    expect(keyLabelled('q')).toBeDefined();
    expect(keyLabelled('m')).toBeDefined();
    expect(keyLabelled('0')).toBeDefined();
    expect(keyLabelled('Space')).toBeDefined();
    expect(keyLabelled('Enter')).toBeDefined();
    expect(keyLabelled('Backspace')).toBeDefined();
  });

  it('swaps to symbols and back', () => {
    openKeyboard({ onText: () => {} });
    tap(keyLabelled('?123'));
    expect(keyLabelled('@')).toBeDefined();
    expect(keyLabelled('q')).toBeUndefined();

    tap(keyLabelled('ABC'));
    expect(keyLabelled('q')).toBeDefined();
  });

  it('names itself for whatever is being typed into', () => {
    openKeyboard({ onText: () => {}, label: 'Recipes' });
    expect(keyboard().getAttribute('aria-label')).toBe('Keyboard for Recipes');
  });

  it('replaces an already-open keyboard rather than stacking two', () => {
    openKeyboard({ onText: () => {} });
    openKeyboard({ onText: () => {} });
    expect(document.querySelectorAll('.hd-kbd')).toHaveLength(1);
  });

  it('reports whether it is open, and closes on demand', () => {
    expect(isKeyboardOpen()).toBe(false);
    openKeyboard({ onText: () => {} });
    expect(isKeyboardOpen()).toBe(true);
    closeKeyboard();
    expect(isKeyboardOpen()).toBe(false);
    expect(keyboard()).toBeNull();
  });

  it('tells its caller when the user dismisses it', () => {
    const onClose = vi.fn();
    openKeyboard({ onText: () => {}, onClose });
    document.querySelector('.hd-kbd__close').dispatchEvent(
      new MouseEvent('pointerdown', { bubbles: true, cancelable: true }),
    );
    expect(onClose).toHaveBeenCalled();
  });
});

describe('focus', () => {
  it('refuses focus on every key', () => {
    // The classic on-screen-keyboard bug: pressing a key focuses the button,
    // the field being typed into blurs, and the next key goes nowhere.
    openKeyboard({ onText: () => {} });
    const event = tap(keyLabelled('a'));
    expect(event.defaultPrevented).toBe(true);
  });

  it('refuses focus on the gaps between keys too', () => {
    openKeyboard({ onText: () => {} });
    const event = tap(keyboard());
    expect(event.defaultPrevented).toBe(true);
  });

  it('keeps its keys out of the tab order', () => {
    // Forty keys in the tab order would bury whatever comes after the field.
    openKeyboard({ onText: () => {} });
    expect(keys().every((key) => key.getAttribute('tabindex') === '-1')).toBe(true);
  });
});

describe('shift', () => {
  it('is one-shot: the next letter is capitalised and the one after is not', () => {
    const typed = [];
    openKeyboard({ onText: (text) => typed.push(text) });

    tap(shiftKey());
    tap(keyLabelled('A'));
    tap(keyLabelled('b'));

    expect(typed).toEqual(['A', 'b']);
  });

  it('locks on a second press and stays locked', () => {
    const typed = [];
    openKeyboard({ onText: (text) => typed.push(text) });

    tap(shiftKey());
    tap(shiftKey());
    tap(keyLabelled('A'));
    tap(keyLabelled('B'));

    expect(typed).toEqual(['A', 'B']);
  });

  it('unlocks on a third press', () => {
    const typed = [];
    openKeyboard({ onText: (text) => typed.push(text) });

    tap(shiftKey());
    tap(shiftKey());
    tap(shiftKey());
    tap(keyLabelled('a'));

    expect(typed).toEqual(['a']);
  });
});

describe('typing into one of our own fields', () => {
  it('inserts at the caret rather than appending', () => {
    const input = field({ value: 'chicken soup' });
    input.setSelectionRange(7, 7);
    openKeyboardFor(input);

    tap(keyLabelled('x'));

    expect(input.value).toBe('chickenx soup');
    expect(input.selectionStart).toBe(8);
  });

  it('fires input, so a widget cannot tell it from a real keyboard', () => {
    const input = field();
    const seen = [];
    input.addEventListener('input', () => seen.push(input.value));
    openKeyboardFor(input);

    tap(keyLabelled('a'));
    tap(keyLabelled('b'));

    expect(seen).toEqual(['a', 'ab']);
  });

  it('does not fire change per character', () => {
    // An `input_text` widget calls a service on `change`. Firing it per letter
    // would send one service call per keystroke.
    const input = field();
    const changes = vi.fn();
    input.addEventListener('change', changes);
    openKeyboardFor(input);

    tap(keyLabelled('a'));
    tap(keyLabelled('b'));

    expect(changes).not.toHaveBeenCalled();
  });

  it('fires change on Enter and closes', () => {
    const input = field();
    const changes = vi.fn();
    input.addEventListener('change', changes);
    openKeyboardFor(input);

    tap(keyLabelled('a'));
    tap(keyLabelled('Enter'));

    expect(changes).toHaveBeenCalledTimes(1);
    expect(isKeyboardOpen()).toBe(false);
  });

  it('submits the form Enter belongs to', () => {
    // This is how the to-do tile adds an item: its add row is a real form.
    const form = document.createElement('form');
    const input = document.createElement('input');
    input.type = 'text';
    form.append(input);
    document.body.append(form);
    form.requestSubmit = vi.fn();

    openKeyboardFor(input);
    tap(keyLabelled('Enter'));

    expect(form.requestSubmit).toHaveBeenCalled();
  });

  it('backspaces one character from the caret, not from the end', () => {
    const input = field({ value: 'abcd' });
    input.setSelectionRange(2, 2);
    openKeyboardFor(input);

    tap(keyLabelled('Backspace'));

    expect(input.value).toBe('acd');
    expect(input.selectionStart).toBe(1);
  });

  it('backspace deletes a selection whole', () => {
    const input = field({ value: 'chicken soup' });
    input.setSelectionRange(7, 12);
    openKeyboardFor(input);

    tap(keyLabelled('Backspace'));

    expect(input.value).toBe('chicken');
  });

  it('backspace on an empty field is a no-op, not an error', () => {
    const input = field({ value: '' });
    openKeyboardFor(input);
    expect(() => tap(keyLabelled('Backspace'))).not.toThrow();
    expect(input.value).toBe('');
  });

  it('labels itself from the field it is typing into', () => {
    const input = field();
    input.placeholder = 'Search recipes';
    openKeyboardFor(input);
    expect(document.querySelector('.hd-kbd__label').textContent).toBe('Search recipes');
  });
});

describe('the remote sink', () => {
  it('reports printable text and named keys separately', () => {
    // They inject differently on the far side: text goes through
    // `Input.insertText`, Enter has to be a real key event.
    const onText = vi.fn();
    const onKey = vi.fn();
    openKeyboard({ onText, onKey });

    tap(keyLabelled('a'));
    tap(keyLabelled('Enter'));
    tap(keyLabelled('Backspace'));

    expect(onText).toHaveBeenCalledWith('a');
    expect(onKey).toHaveBeenNthCalledWith(1, 'Enter');
    expect(onKey).toHaveBeenNthCalledWith(2, 'Backspace');
  });

  it('sends a space as text, not as a key name', () => {
    const onText = vi.fn();
    openKeyboard({ onText });
    tap(keyLabelled('Space'));
    expect(onText).toHaveBeenCalledWith(' ');
  });
});

describe('showing itself when a field takes focus', () => {
  it('opens for a text input', () => {
    autoKeyboard();
    const input = field();
    input.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));
    expect(isKeyboardOpen()).toBe(true);
  });

  it('opens for a textarea', () => {
    autoKeyboard();
    const area = document.createElement('textarea');
    document.body.append(area);
    area.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));
    expect(isKeyboardOpen()).toBe(true);
  });

  it('ignores a checkbox, a button and a range', () => {
    autoKeyboard();
    for (const type of ['checkbox', 'button', 'range', 'color']) {
      const input = field({ type });
      input.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));
      expect(isKeyboardOpen(), type).toBe(false);
    }
  });

  it('ignores a read-only field', () => {
    autoKeyboard();
    const input = field();
    input.readOnly = true;
    input.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));
    expect(isKeyboardOpen()).toBe(false);
  });

  it('honours an explicit opt-out', () => {
    autoKeyboard();
    const input = field();
    input.dataset.noKeyboard = '';
    input.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));
    expect(isKeyboardOpen()).toBe(false);
  });

  it('detaches cleanly', () => {
    autoKeyboard();
    detachAuto();
    detachAuto = null;
    const input = field();
    input.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));
    expect(isKeyboardOpen()).toBe(false);
  });
});

describe('keeping the field in view', () => {
  const lift = () => document.documentElement.style.getPropertyValue('--hd-kbd-lift');

  /**
   * jsdom lays nothing out, so every box is stated. Keyed on class rather than
   * on the element, because the keyboard does not exist until it is opened and
   * the measurement happens inside that call.
   */
  function layout({ fieldBottom, keyboardTop }) {
    const real = Element.prototype.getBoundingClientRect;
    Element.prototype.getBoundingClientRect = function boxes() {
      if (this.classList?.contains('hd-kbd')) {
        return { top: keyboardTop, bottom: 1080, left: 0, right: 1920, width: 1920, height: 1080 - keyboardTop };
      }
      if (this.tagName === 'INPUT') {
        return { top: fieldBottom - 40, bottom: fieldBottom, left: 0, right: 200, width: 200, height: 40 };
      }
      return real.call(this);
    };
    return () => {
      Element.prototype.getBoundingClientRect = real;
    };
  }

  beforeEach(() => {
    document.documentElement.style.removeProperty('--hd-kbd-lift');
  });

  it('slides the page up when the keyboard would cover the field', () => {
    // A panel's canvas is exactly the size of its screen and does not scroll,
    // so `scrollIntoView` has nothing to do — a field in the bottom third
    // would simply be underneath the keys.
    const restore = layout({ fieldBottom: 940, keyboardTop: 680 });
    try {
      openKeyboardFor(field());
      // 940 + 16 of clearance - 680.
      expect(lift()).toBe('276px');
    } finally {
      restore();
    }
  });

  it('leaves the page alone when the field is already clear', () => {
    const restore = layout({ fieldBottom: 140, keyboardTop: 680 });
    try {
      openKeyboardFor(field());
      expect(lift()).toBe('');
    } finally {
      restore();
    }
  });

  it('puts the page back when the keyboard closes', () => {
    const restore = layout({ fieldBottom: 940, keyboardTop: 680 });
    try {
      openKeyboardFor(field());
      closeKeyboard();
    } finally {
      restore();
    }
    // Including when something else closes it — a screensaver, a directive. A
    // dashboard left sitting 200px up the screen is worse than the keyboard.
    expect(lift()).toBe('');
  });
});

describe('showing that it was pressed', () => {
  it('lights the key and then clears it', () => {
    // The clear ran off a timer that read `currentTarget`, which is null once
    // dispatch is over: it threw inside the timer where nothing catches it, so
    // every key lit on first touch and stayed lit for the rest of the session.
    vi.useFakeTimers();
    try {
      openKeyboard({ onText: () => {} });
      const key = keyLabelled('a');
      tap(key);
      expect(key.classList.contains('is-pressed')).toBe(true);

      expect(() => vi.advanceTimersByTime(200)).not.toThrow();
      expect(key.classList.contains('is-pressed')).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it('clears the key even after the keyboard has closed under it', () => {
    vi.useFakeTimers();
    try {
      openKeyboard({ onText: () => {} });
      const key = keyLabelled('a');
      tap(key);
      closeKeyboard();
      expect(() => vi.advanceTimersByTime(200)).not.toThrow();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('a device with its own keyboard', () => {
  it('phones and the Android tablet have one; a Pi kiosk does not', async () => {
    const { hasNativeKeyboard } = await import('./keyboard.js');
    expect(hasNativeKeyboard({ userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)' })).toBe(true);
    expect(hasNativeKeyboard({ userAgent: 'Mozilla/5.0 (Linux; Android 16; Tablet) Chrome/155' })).toBe(true);
    expect(hasNativeKeyboard({ userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', maxTouchPoints: 5 })).toBe(true);
    expect(hasNativeKeyboard({ userAgent: 'Mozilla/5.0 (X11; Linux aarch64) Chrome/131' })).toBe(false);
  });
});

describe('putting itself away (the kitchen, 2026-11-26)', () => {
  const pressClose = () => tap(document.querySelector('.hd-kbd__close'));
  const clickOn = (node) => node.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));

  it('swallows the click a closing tap still owes, so the sheet under the × stays', () => {
    const backdrop = document.createElement('div');
    const onBackdrop = vi.fn();
    backdrop.addEventListener('click', onBackdrop);
    document.body.append(backdrop);
    openKeyboardFor(field());
    pressClose();
    // The tap's click lands on what is under the finger now the keys are gone.
    clickOn(backdrop);
    expect(onBackdrop).not.toHaveBeenCalled();
    // Only that one: the next tap is somebody's.
    clickOn(backdrop);
    expect(onBackdrop).toHaveBeenCalledTimes(1);
  });

  it('swallows it after Enter too, so a result row under Enter does not play', () => {
    const row = document.createElement('button');
    const onRow = vi.fn();
    row.addEventListener('click', onRow);
    document.body.append(row);
    openKeyboardFor(field());
    tap(keyLabelled('Enter'));
    clickOn(row);
    expect(onRow).not.toHaveBeenCalled();
  });

  it('leaves clicks alone while typing', () => {
    const row = document.createElement('button');
    const onRow = vi.fn();
    row.addEventListener('click', onRow);
    document.body.append(row);
    const start = Date.now();
    const now = vi.spyOn(Date, 'now').mockReturnValue(start);
    try {
      openKeyboardFor(field());
      now.mockReturnValue(start + 2000);
      tap(keyLabelled('q'));
      clickOn(row);
      expect(onRow).toHaveBeenCalled();
    } finally {
      now.mockRestore();
    }
  });

  it('swallows the focusing tap\'s click when the sheet moved out from under it, but not one on the field', () => {
    // An 800x480 sheet made room for the keys and the tap's click landed on
    // its backdrop, closing it the moment its search field was tapped.
    const backdrop = document.createElement('div');
    const onBackdrop = vi.fn();
    backdrop.addEventListener('click', onBackdrop);
    document.body.append(backdrop);
    const input = field();
    const onField = vi.fn();
    input.addEventListener('click', onField);
    openKeyboardFor(field()); // installs the watch on taps
    closeKeyboard();
    // The finger that focuses the field.
    input.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true }));
    openKeyboardFor(input);
    clickOn(backdrop);
    expect(onBackdrop).not.toHaveBeenCalled();
    openKeyboardFor(field());
    closeKeyboard();
    const other = field();
    other.addEventListener('click', onField);
    other.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true }));
    openKeyboardFor(other);
    clickOn(other);
    expect(onField).toHaveBeenCalled();
    // A focus no finger made (a dialog's autofocus) owes no click.
    closeKeyboard();
    const later = Date.now() + 5000;
    const now = vi.spyOn(Date, 'now').mockReturnValue(later);
    try {
      openKeyboardFor(field());
      const onBackdrop2 = vi.fn();
      backdrop.addEventListener('click', onBackdrop2);
      clickOn(backdrop);
      expect(onBackdrop2).toHaveBeenCalled();
    } finally {
      now.mockRestore();
    }
  });

  it('lets go of the field, so a second tap on it brings the keyboard back', () => {
    autoKeyboard();
    const input = field();
    input.focus();
    expect(isKeyboardOpen()).toBe(true);
    pressClose();
    expect(isKeyboardOpen()).toBe(false);
    expect(document.activeElement).not.toBe(input);
    input.focus();
    expect(isKeyboardOpen()).toBe(true);
  });

  it('is one keyboard when a field asks twice (its own focus and the panel focusin)', () => {
    const input = field();
    openKeyboardFor(input);
    const first = keyboard();
    openKeyboardFor(input);
    expect(keyboard()).toBe(first);
  });

  it('says how tall it is while up; the room it takes goes with it', () => {
    const root = document.documentElement;
    openKeyboardFor(field());
    expect(root.classList.contains('hd-kbd-open')).toBe(true);
    expect(root.style.getPropertyValue('--hd-kbd-height')).toMatch(/px$/);
    closeKeyboard();
    // The inset rules act only under hd-kbd-open; the height itself stays
    // written (rewriting a custom property on the root restyles the document).
    expect(root.classList.contains('hd-kbd-open')).toBe(false);
  });

  it('measures where it will stand, not where it is while sliding in', () => {
    // The box is still translated off the glass when the lift is decided.
    const real = Element.prototype.getBoundingClientRect;
    const offset = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetHeight');
    Element.prototype.getBoundingClientRect = function boxes() {
      if (this.classList?.contains('hd-kbd')) return { top: 1080, bottom: 1500, left: 0, right: 1920, width: 1920, height: 420 };
      if (this.tagName === 'INPUT') return { top: 900, bottom: 940, left: 0, right: 200, width: 200, height: 40 };
      return real.call(this);
    };
    Object.defineProperty(HTMLElement.prototype, 'offsetHeight', {
      configurable: true,
      get() { return this.classList?.contains('hd-kbd') ? 420 : 0; },
    });
    const innerBefore = window.innerHeight;
    window.innerHeight = 1080;
    try {
      openKeyboardFor(field());
      // 940 + 16 - (1080 - 420).
      expect(document.documentElement.style.getPropertyValue('--hd-kbd-lift')).toBe('296px');
    } finally {
      Element.prototype.getBoundingClientRect = real;
      if (offset) Object.defineProperty(HTMLElement.prototype, 'offsetHeight', offset);
      window.innerHeight = innerBefore;
      closeKeyboard();
    }
  });
});

describe('its CSS', () => {
  it('insets the sheets and full screens above the keys while it is up', async () => {
    const { readFileSync } = await import('node:fs');
    const { runtimeCssFiles } = await import('../../tools/runtime-css.mjs');
    const css = readFileSync(runtimeCssFiles().find((file) => file.endsWith('/keyboard.css')), 'utf8');
    expect(css).toMatch(/:root\.hd-kbd-open \.hd-win__overlay\s*\{[^}]*padding-bottom:\s*calc\(var\(--hd-kbd-height/);
    expect(css).toMatch(/:root\.hd-kbd-open \.hd-detail\s*\{[^}]*bottom:\s*var\(--hd-kbd-height/);
  });
});

describe('kept between opens (uiqa crawl 2026-11-27: a 54-109 ms build on the tap)', () => {
  it('a second open attaches the same keys instead of building new ones, with shift reset', () => {
    openKeyboard({ onText: () => {}, label: 'Search recipes' });
    const first = keys()[0];
    closeKeyboard();
    expect(keyboard()).toBeNull();
    openKeyboard({ onText: () => {}, label: 'Search music' });
    expect(keys()[0]).toBe(first);
    expect(keyboard().getAttribute('aria-label')).toBe('Keyboard for Search music');
    tap(keyLabelled('Shift'));
    closeKeyboard();
    const typed = [];
    openKeyboard({ onText: (t) => typed.push(t) });
    tap(keyLabelled('a'));
    // This open's own handler, lower case (the shift of the last open is gone).
    expect(typed).toEqual(['a']);
    closeKeyboard();
  });

  it('follows the night palette (warm tokens under hd-win-night)', async () => {
    const { readFileSync } = await import('node:fs');
    const { runtimeCssFiles, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    // The warm values are window tokens now (tokens/root.css --hd-win-*), resolved to today's literals.
    const css = resolveWindowTokens(readFileSync(runtimeCssFiles().find((file) => file.endsWith('/keyboard.css')), 'utf8'));
    expect(css).toMatch(/:root\.hd-win-night \.hd-kbd\s*\{[^}]*--hd-accent:\s*#8a5a32/);
  });
});

describe('the ghost-click guard leaves the release alone (audit M2)', () => {
  it('lets the pointerup through, so press feedback can clear', () => {
    const row = document.createElement('button');
    const onUp = vi.fn();
    row.addEventListener('pointerup', onUp);
    document.body.append(row);
    openKeyboardFor(field());
    tap(document.querySelector('.hd-kbd__close'));
    // The ghost guard is armed now; the click is swallowed, the release is not.
    row.dispatchEvent(new MouseEvent('pointerup', { bubbles: true, cancelable: true }));
    expect(onUp).toHaveBeenCalledTimes(1);
  });
});

describe('a field that goes away (audit M3)', () => {
  const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
  const root = document.documentElement;

  it('closes, and puts the page back, when its field leaves the page', async () => {
    const input = field();
    openKeyboardFor(input);
    root.classList.add('hd-kbd-lifted');
    root.style.setProperty('--hd-kbd-lift', '120px');
    expect(isKeyboardOpen()).toBe(true);
    input.remove();
    await settle();
    expect(isKeyboardOpen()).toBe(false);
    expect(keyboard()).toBeNull();
    expect(root.classList.contains('hd-kbd-open')).toBe(false);
    expect(root.classList.contains('hd-kbd-lifted')).toBe(false);
    expect(root.style.getPropertyValue('--hd-kbd-lift')).toBe('');
  });

  it('closes when the field is made inert or hidden', async () => {
    const box = document.createElement('div');
    const input = document.createElement('input');
    box.append(input);
    document.body.append(box);
    openKeyboardFor(input);
    box.setAttribute('inert', '');
    await settle();
    expect(isKeyboardOpen()).toBe(false);

    box.removeAttribute('inert');
    openKeyboardFor(input);
    box.hidden = true;
    await settle();
    expect(isKeyboardOpen()).toBe(false);
  });

  it('stays up while the page changes around a field still there', async () => {
    const input = field();
    openKeyboardFor(input);
    document.body.append(document.createElement('div'));
    await settle();
    expect(isKeyboardOpen()).toBe(true);
  });

  it('closeKeyboard is safe twice, and clears a leftover lift with no keyboard up', () => {
    closeKeyboard();
    root.classList.add('hd-kbd-open', 'hd-kbd-lifted');
    root.style.setProperty('--hd-kbd-lift', '80px');
    expect(() => { closeKeyboard(); closeKeyboard(); }).not.toThrow();
    expect(root.classList.contains('hd-kbd-open')).toBe(false);
    expect(root.classList.contains('hd-kbd-lifted')).toBe(false);
    expect(root.style.getPropertyValue('--hd-kbd-lift')).toBe('');
  });
});

describe('leaving the glass whole (core/glass.js)', () => {
  it('draws the glass again when the keyboard goes, whoever closed it', async () => {
    const { _resetGlass } = await import('./glass.js');
    _resetGlass();
    vi.stubGlobal('requestAnimationFrame', () => 0);
    openKeyboardFor(field());
    closeKeyboard();
    expect(document.querySelector('.hd-glass-refresh')).not.toBeNull();
    _resetGlass();
  });
});
