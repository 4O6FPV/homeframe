import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { installFocus, tabbablesIn, topLayerOf } from './window-focus.js';
import { sheetFrame } from './window-parts.js';

/* The keyboard in the window (window-focus.js): a sheet over the board keeps
 * the focus, and a key that opens or closes one takes it along. */

function button(text, cls = '') {
  const b = document.createElement('button');
  b.type = 'button';
  b.textContent = text;
  if (cls) b.className = cls;
  return b;
}

function overlay(...controls) {
  const o = document.createElement('div');
  o.className = 'hd-win__overlay';
  const sheet = document.createElement('div');
  sheet.className = 'hd-win__sheet';
  sheet.append(...controls);
  o.append(sheet);
  return o;
}

const tab = (shiftKey = false) => {
  const event = new KeyboardEvent('keydown', { key: 'Tab', shiftKey, bubbles: true, cancelable: true });
  document.activeElement.dispatchEvent(event);
  return event;
};

let w;
let tile;

beforeEach(() => {
  const root = document.createElement('div');
  root.className = 'hd-win';
  tile = button('Kitchen lights', 'hd-win__tile');
  root.append(tile);
  document.body.append(root);
  w = { root };
  installFocus(w);
});

afterEach(() => {
  w.releaseFocus?.();
  document.body.replaceChildren();
});

describe('the window keeps the keyboard in the sheet in front', () => {
  it('Tab from the board under a sheet goes into the sheet, and round it', () => {
    const close = button('Close', 'hd-win__close');
    const rooms = button('Rooms', 'hd-win__chip');
    const sheet = overlay(close, rooms);
    w.root.append(sheet);
    tile.focus();

    expect(tab().defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(close);
    // The last control goes round to the first, and Shift+Tab back.
    rooms.focus();
    expect(tab().defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(close);
    expect(tab(true).defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(rooms);
    // In between, the browser moves it.
    close.focus();
    expect(tab().defaultPrevented).toBe(false);
  });

  it('only the layer in front: a covered or closing one is not', () => {
    const under = overlay(button('Back', 'hd-win__back'));
    under.classList.add('is-under');
    const top = overlay(button('Close', 'hd-win__close'));
    w.root.append(under, top);
    expect(topLayerOf(w.root)).toBe(top);
    top.classList.add('is-closing');
    expect(topLayerOf(w.root)).toBeNull();
  });

  it('with nothing open, Tab is the browser’s', () => {
    tile.focus();
    expect(tab().defaultPrevented).toBe(false);
  });

  it('the detail screen keeps its own', () => {
    w.root.append(overlay(button('Close', 'hd-win__close')));
    const detail = document.createElement('div');
    detail.className = 'hd-detail';
    document.body.append(detail);
    tile.focus();
    expect(tab().defaultPrevented).toBe(false);
  });

  it('skips what is hidden or out of reach', () => {
    const hidden = button('Hidden');
    hidden.hidden = true;
    const inert = document.createElement('div');
    inert.setAttribute('inert', '');
    inert.append(button('Inert'));
    const shown = button('Shown');
    const sheet = overlay(hidden, inert, shown);
    expect(tabbablesIn(sheet)).toEqual([shown]);
  });
});

describe('a key that opens takes the focus along; a finger does not', () => {
  it('opened with a key: Back, else Close; closed with a key: back to what opened it', () => {
    tile.focus();
    tile.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    const back = button('Back', 'hd-win__back');
    const sheet = overlay(button('Close', 'hd-win__close'), back);
    w.root.append(sheet);
    w.focusLayer({ overlay: sheet });
    expect(document.activeElement).toBe(back);

    sheet.remove();
    document.activeElement.blur();
    w.focusLayer(null);
    expect(document.activeElement).toBe(tile);
  });

  it('opened with a finger: the focus stays where the browser put it', () => {
    tile.focus();
    tile.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    const sheet = overlay(button('Close', 'hd-win__close'));
    w.root.append(sheet);
    w.focusLayer({ overlay: sheet });
    expect(document.activeElement).toBe(tile);
  });
});

describe('a sheet says what it is', () => {
  it('a modal dialog named by its title', () => {
    const title = document.createElement('h2');
    title.className = 'hd-win__section-title';
    title.textContent = 'Kitchen';
    const { body } = sheetFrame({ children: [title], onClose: () => {} });
    expect(body.getAttribute('role')).toBe('dialog');
    expect(body.getAttribute('aria-modal')).toBe('true');
    expect(body.querySelector(`#${body.getAttribute('aria-labelledby')}`)).toBe(title);
  });
});

describe('a sheet of several parts is named by what it is for', () => {
  it('its label, not its first part\'s title', () => {
    const title = document.createElement('h2');
    title.className = 'hd-win__section-title';
    title.textContent = 'Lights';
    const { body } = sheetFrame({ children: [title], onClose: () => {}, split: true, label: 'Kitchen' });
    expect(body.getAttribute('aria-label')).toBe('Kitchen');
    expect(body.hasAttribute('aria-labelledby')).toBe(false);
  });
});

describe('the alert card takes the focus and gives it back', () => {
  function card() {
    const o = document.createElement('div');
    o.className = 'hd-win__overlay is-attention';
    const box = document.createElement('section');
    box.setAttribute('role', 'alertdialog');
    box.setAttribute('aria-modal', 'true');
    box.tabIndex = -1;
    const dismiss = button('Dismiss', 'hd-win__chip');
    box.append(dismiss);
    o.append(box);
    return { o, box, dismiss };
  }

  it('the card itself, not a control; back where it was when it goes', () => {
    const { o, box, dismiss } = card();
    tile.focus();
    w.root.append(o);
    w.focusCard(o);
    expect(document.activeElement).toBe(box);
    // Tab from the card goes to its first control, Shift+Tab to its last: never out.
    expect(tab().defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(dismiss);
    box.focus();
    expect(tab(true).defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(dismiss);
    w.unfocusCard(o);
    o.remove();
    expect(document.activeElement).toBe(tile);
  });

  it('one card for another comes back to where the first came from', () => {
    const first = card();
    tile.focus();
    w.root.append(first.o);
    w.focusCard(first.o);
    first.o.remove();
    const second = card();
    w.root.append(second.o);
    w.focusCard(second.o);
    expect(document.activeElement).toBe(second.box);
    w.unfocusCard(second.o);
    expect(document.activeElement).toBe(tile);
  });

  it('over a sheet: back to where the focus was in the sheet once it is back in reach', () => {
    const rooms = button('Rooms', 'hd-win__chip');
    const sheet = overlay(button('Close', 'hd-win__close'), rooms);
    w.root.append(sheet);
    rooms.focus();
    // The card's arrival holds the sheet (core/layer.js): inert, its focus let go.
    sheet.setAttribute('inert', '');
    rooms.blur();
    const { o, box } = card();
    w.root.append(o);
    w.focusCard(o);
    expect(document.activeElement).toBe(box);
    sheet.removeAttribute('inert');
    w.unfocusCard(o);
    o.remove();
    expect(document.activeElement).toBe(rooms);
  });

  it('a field on a device keyboard keeps it too', () => {
    const field = document.createElement('input');
    w.root.append(field);
    field.focus();
    const { o } = card();
    w.root.append(o);
    w.focusCard(o);
    expect(document.activeElement).toBe(field);
  });

  it('a field being typed into on the on-screen keys keeps it', () => {
    const field = document.createElement('input');
    w.root.append(field);
    field.focus();
    document.documentElement.classList.add('hd-kbd-open');
    try {
      const { o } = card();
      w.root.append(o);
      w.focusCard(o);
      expect(document.activeElement).toBe(field);
    } finally {
      document.documentElement.classList.remove('hd-kbd-open');
    }
  });

  it('the focus moved on by the person stays where they put it', () => {
    const { o } = card();
    const other = button('Other');
    document.body.append(other);
    tile.focus();
    w.root.append(o);
    w.focusCard(o);
    other.focus();
    w.unfocusCard(o);
    expect(document.activeElement).toBe(other);
  });
});

describe('the window lets go', () => {
  it('a dialog of its own over the window keeps its focus (the PIN confirm)', () => {
    w.root.append(overlay(button('Close', 'hd-win__close')));
    const dialog = document.createElement('div');
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    const ok = button('OK');
    dialog.append(ok);
    document.body.append(dialog);
    ok.focus();
    expect(tab().defaultPrevented).toBe(false);
    expect(document.activeElement).toBe(ok);
  });

  it('its document listeners go with the face', () => {
    w.root.append(overlay(button('Close', 'hd-win__close')));
    w.releaseFocus();
    tile.focus();
    expect(tab().defaultPrevented).toBe(false);
  });
});
