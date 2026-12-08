// A screen set to take no touch (issue #222): what is dropped and what is not.
import { afterEach, describe, expect, it } from 'vitest';

import { REMOTE_TAP_MS, createIgnoreTouch, fromTouch, setIgnoreTouch } from './ignore-touch.js';

/** Dispatches an event at a button and says whether a page listener heard it. */
function harness() {
  const button = document.createElement('button');
  document.body.append(button);
  const heard = [];
  const types = ['pointerdown', 'pointerup', 'click', 'touchstart', 'touchend', 'mousedown', 'keydown'];
  // The page's own listeners: the idle clock's on the document (capture), a tile's on itself.
  const onDoc = (event) => heard.push(`doc:${event.type}`);
  const onButton = (event) => heard.push(`button:${event.type}`);
  for (const type of types) {
    document.addEventListener(type, onDoc, { capture: true });
    button.addEventListener(type, onButton);
  }
  const send = (type, init = {}, extra = {}) => {
    heard.length = 0;
    const event = new Event(type, { bubbles: true, cancelable: true });
    Object.assign(event, init);
    for (const [key, value] of Object.entries(extra)) Object.defineProperty(event, key, { value });
    button.dispatchEvent(event);
    return { heard: [...heard], prevented: event.defaultPrevented };
  };
  const done = () => {
    for (const type of types) document.removeEventListener(type, onDoc, { capture: true });
    button.remove();
  };
  return { send, done };
}

describe('ignore touch', () => {
  let page;
  let guard;
  let clock = 10_000;

  afterEach(() => {
    guard?.set(false);
    page?.done();
    delete window.__hfRemoteTap;
    setIgnoreTouch(false);
    clock = 10_000;
  });

  const start = () => {
    page = harness();
    guard = createIgnoreTouch({ win: window, now: () => clock });
    guard.set(true);
  };

  it('knows a finger from a mouse, a pen and a key', () => {
    expect(fromTouch({ type: 'touchstart' })).toBe(true);
    expect(fromTouch({ type: 'pointerdown', pointerType: 'touch' })).toBe(true);
    expect(fromTouch({ type: 'click', pointerType: 'touch' })).toBe(true);
    expect(fromTouch({ type: 'pointerdown', pointerType: 'mouse' })).toBe(false);
    expect(fromTouch({ type: 'pointerdown', pointerType: 'pen' })).toBe(false);
    expect(fromTouch({ type: 'click', pointerType: 'mouse' })).toBe(false);
    // The mouse events a browser makes up after a touch say where they came from.
    expect(fromTouch({ type: 'mousedown', sourceCapabilities: { firesTouchEvents: true } })).toBe(true);
    expect(fromTouch({ type: 'mousedown', sourceCapabilities: { firesTouchEvents: false } })).toBe(false);
    expect(fromTouch({ type: 'mousedown' })).toBe(false);
    expect(fromTouch({ type: 'keydown' })).toBe(false);
  });

  it('drops a touch before any listener of the page, and stops what it would have done', () => {
    start();
    for (const type of ['pointerdown', 'pointerup', 'click']) {
      expect(page.send(type, {}, { pointerType: 'touch' })).toEqual({ heard: [], prevented: true });
    }
    expect(page.send('touchstart')).toEqual({ heard: [], prevented: true });
    expect(page.send('touchend')).toEqual({ heard: [], prevented: true });
    expect(page.send('mousedown', {}, { sourceCapabilities: { firesTouchEvents: true } }).heard).toEqual([]);
  });

  it('leaves a mouse and a keyboard alone', () => {
    start();
    for (const type of ['pointerdown', 'click']) {
      expect(page.send(type, {}, { pointerType: 'mouse' })).toEqual({
        heard: [`doc:${type}`, `button:${type}`], prevented: false,
      });
    }
    expect(page.send('mousedown').heard).toEqual(['doc:mousedown', 'button:mousedown']);
    expect(page.send('keydown').heard).toEqual(['doc:keydown', 'button:keydown']);
  });

  it('listens to touch again once it is turned off', () => {
    start();
    guard.set(false);
    expect(guard.on).toBe(false);
    expect(page.send('pointerdown', {}, { pointerType: 'touch' }).heard).toEqual([
      'doc:pointerdown', 'button:pointerdown',
    ]);
  });

  it('lets the admin’s remote tap through, for a moment after the agent marks it', () => {
    start();
    window.__hfRemoteTap = clock;
    clock += REMOTE_TAP_MS - 1;
    expect(page.send('touchstart').heard).toEqual(['doc:touchstart', 'button:touchstart']);
    clock += 1;
    expect(page.send('touchstart').heard).toEqual([]);
    // A mark from a page before this one (its clock ahead of ours) lets nothing through.
    window.__hfRemoteTap = clock + 60_000;
    expect(page.send('touchstart').heard).toEqual([]);
  });

  it('remembers the server’s word for a start with the server away', () => {
    expect(setIgnoreTouch(undefined)).toBe(false);
    expect(setIgnoreTouch(true)).toBe(true);
    expect(localStorage.getItem('hf.ignoreTouch')).toBe('1');
    expect(setIgnoreTouch(undefined)).toBe(true);
    expect(setIgnoreTouch(false)).toBe(false);
    expect(localStorage.getItem('hf.ignoreTouch')).toBeNull();
    expect(setIgnoreTouch(undefined)).toBe(false);
  });
});
