/**
 * A press on a way into music mode (./intent.js): which presses build ahead,
 * and which let what they built go. The lifecycle itself is stubbed here
 * (./screen.test.js runs it for real).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { musicModePress, PRESS_HOLD_MS, PRESS_SLOP_PX, RELEASE_GRACE_MS } from './intent.js';

const ptr = (type, { x = 50, y = 50, id = 1, primary = true, button = 0 } = {}) =>
  Object.assign(new Event(type, { bubbles: true }), { pointerId: id, isPrimary: primary, button, clientX: x, clientY: y });

let node;
let prepare;
let cancel;
let request;
let off;

beforeEach(() => {
  vi.useFakeTimers();
  document.body.replaceChildren();
  const list = document.createElement('div');
  node = document.createElement('button');
  list.append(node);
  document.body.append(list);
  prepare = vi.fn(() => true);
  cancel = vi.fn();
  request = vi.fn(() => [{ api: 'api' }, { preferRooms: ['Kitchen'] }]);
  off = musicModePress(node, request, { prepare, cancel });
});

afterEach(() => {
  off();
  vi.useRealTimers();
});

describe('which presses build ahead', () => {
  it('a finger still for PRESS_HOLD_MS asks for what the click will open', () => {
    node.dispatchEvent(ptr('pointerdown'));
    vi.advanceTimersByTime(PRESS_HOLD_MS - 1);
    expect(prepare).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(prepare).toHaveBeenCalledWith({ api: 'api' }, { preferRooms: ['Kitchen'], origin: null }, expect.objectContaining({ steady: expect.any(Function) }));
  });

  it('a tap quicker than that builds nothing (the click opens as before)', () => {
    node.dispatchEvent(ptr('pointerdown'));
    vi.advanceTimersByTime(30);
    node.dispatchEvent(ptr('pointerup'));
    node.click();
    vi.advanceTimersByTime(1000);
    expect(prepare).not.toHaveBeenCalled();
    expect(cancel).not.toHaveBeenCalled();
  });

  it('a drag that starts before the hold builds nothing', () => {
    node.dispatchEvent(ptr('pointerdown'));
    node.dispatchEvent(ptr('pointermove', { y: 50 + PRESS_SLOP_PX + 2 }));
    vi.advanceTimersByTime(200);
    expect(prepare).not.toHaveBeenCalled();
  });

  it('a jitter inside the slop is still a press', () => {
    node.dispatchEvent(ptr('pointerdown'));
    node.dispatchEvent(ptr('pointermove', { x: 53, y: 56 }));
    vi.advanceTimersByTime(PRESS_HOLD_MS);
    expect(prepare).toHaveBeenCalledTimes(1);
  });

  it('a second finger, a mouse\'s other button, or nothing to open build nothing', () => {
    node.dispatchEvent(ptr('pointerdown', { primary: false }));
    node.dispatchEvent(ptr('pointerdown', { button: 2 }));
    vi.advanceTimersByTime(100);
    request.mockReturnValueOnce(null);
    node.dispatchEvent(ptr('pointerdown'));
    vi.advanceTimersByTime(100);
    expect(prepare).not.toHaveBeenCalled();
  });
});

describe('what a press built goes when it was something else', () => {
  const held = () => {
    node.dispatchEvent(ptr('pointerdown'));
    vi.advanceTimersByTime(PRESS_HOLD_MS);
    expect(prepare).toHaveBeenCalledTimes(1);
  };

  it('kept for the click that follows the lift', () => {
    held();
    node.dispatchEvent(ptr('pointerup'));
    // A touch's leave comes after its up: not a cancel.
    node.dispatchEvent(ptr('pointerleave'));
    node.dispatchEvent(ptr('lostpointercapture'));
    vi.advanceTimersByTime(5);
    node.click();
    vi.advanceTimersByTime(RELEASE_GRACE_MS * 2);
    // The click's own handler took it (or, if it opened something else, it goes).
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it('moved past the slop: a scroll on its way', () => {
    held();
    node.dispatchEvent(ptr('pointermove', { x: 50 + PRESS_SLOP_PX + 1 }));
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it('cancelled by the browser (it took the touch for a pan)', () => {
    held();
    node.dispatchEvent(ptr('pointercancel'));
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it('the finger left the control while still down', () => {
    held();
    node.dispatchEvent(ptr('pointerleave'));
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it('what it is in scrolled; something else scrolling is not its business', () => {
    held();
    const other = document.createElement('div');
    document.body.append(other);
    other.dispatchEvent(new Event('scroll'));
    expect(cancel).not.toHaveBeenCalled();
    node.parentElement.dispatchEvent(new Event('scroll'));
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it('lifted with no click after it', () => {
    held();
    node.dispatchEvent(ptr('pointerup'));
    vi.advanceTimersByTime(RELEASE_GRACE_MS - 1);
    expect(cancel).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it('a new press lets the last one\'s build go first', () => {
    held();
    node.dispatchEvent(ptr('pointerdown'));
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it('taken off: nothing listens any more', () => {
    held();
    off();
    expect(cancel).toHaveBeenCalledTimes(1);
    node.dispatchEvent(ptr('pointerdown'));
    vi.advanceTimersByTime(200);
    expect(prepare).toHaveBeenCalledTimes(1);
  });

  it('taken out of the document under the finger: the lift the control never hears ends it', () => {
    held();
    node.remove();
    document.body.dispatchEvent(ptr('pointerup'));
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it('a lift on the control itself is its own (the click is still coming)', () => {
    held();
    node.dispatchEvent(ptr('pointerup'));
    expect(cancel).not.toHaveBeenCalled();
  });

  it('taken out of the document before the hold: nothing is built for it', () => {
    node.dispatchEvent(ptr('pointerdown'));
    node.remove();
    vi.advanceTimersByTime(PRESS_HOLD_MS);
    expect(prepare).not.toHaveBeenCalled();
  });
});

describe('drawing ahead waits for a steadier press', () => {
  it('steady() says so only once the finger has been down and still RENDER_HOLD_MS', async () => {
    const { RENDER_HOLD_MS, STILL_PX } = await import('./intent.js');
    node.dispatchEvent(ptr('pointerdown'));
    vi.advanceTimersByTime(PRESS_HOLD_MS);
    const { steady } = prepare.mock.calls[0][2];
    expect(steady()).toBe(false);
    vi.advanceTimersByTime(RENDER_HOLD_MS - PRESS_HOLD_MS);
    expect(steady()).toBe(true);
    // A drift past STILL_PX (inside the slop: still a press) may be a scroll starting: not drawn.
    node.dispatchEvent(ptr('pointermove', { x: 50 + STILL_PX + 1 }));
    expect(steady()).toBe(false);
    expect(cancel).not.toHaveBeenCalled();
  });

  it('lifted, it is not drawn ahead any more (the click shows it)', async () => {
    const { RENDER_HOLD_MS } = await import('./intent.js');
    node.dispatchEvent(ptr('pointerdown'));
    vi.advanceTimersByTime(RENDER_HOLD_MS);
    const { steady } = prepare.mock.calls[0][2];
    node.dispatchEvent(ptr('pointerup'));
    expect(steady()).toBe(false);
  });
});
