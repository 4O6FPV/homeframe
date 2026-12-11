/** An `open` directive (a voice request, #131) reaches the mounted face. */
import { describe, expect, it, vi } from 'vitest';

import { onCloseRequest, onOpenRequest, requestClose, requestOpen } from './open-request.js';

describe('a request to open something on this screen', () => {
  it('opens the calendar on the face that is listening', () => {
    const open = vi.fn();
    const stop = onOpenRequest(open);
    expect(requestOpen({ type: 'open', path: 'calendar' })).toBe(true);
    expect(open).toHaveBeenCalledWith('calendar');
    stop();
    requestOpen({ type: 'open', path: 'calendar' });
    expect(open).toHaveBeenCalledTimes(1);
  });

  it('opens nothing it does not list', () => {
    const open = vi.fn();
    const stop = onOpenRequest(open);
    expect(requestOpen({ type: 'open', path: 'https://example.com' })).toBe(false);
    expect(requestOpen({ type: 'open', path: 'house/wifi' })).toBe(false);
    expect(requestOpen({ type: 'open' })).toBe(false);
    window.dispatchEvent(new CustomEvent('homeframe-open', { detail: { path: 'wifi' } }));
    expect(open).not.toHaveBeenCalled();
    stop();
  });
});

describe('what a wall screen opens by voice (#241)', () => {
  it('opens the weather and the shopping list as it opens the calendar', () => {
    const open = vi.fn();
    const stop = onOpenRequest(open);
    expect(requestOpen({ type: 'open', path: 'weather' })).toBe(true);
    expect(requestOpen({ type: 'open', path: 'shopping' })).toBe(true);
    expect(open.mock.calls).toEqual([['weather'], ['shopping']]);
    // Cameras are not opened this way.
    expect(requestOpen({ type: 'open', path: 'cameras' })).toBe(false);
    stop();
  });
});

describe('"close that" on this screen (#241)', () => {
  it('reaches the face that is listening, and no face is no error', () => {
    expect(() => requestClose()).not.toThrow();
    const close = vi.fn();
    const stop = onCloseRequest(close);
    requestClose();
    expect(close).toHaveBeenCalledTimes(1);
    stop();
    requestClose();
    expect(close).toHaveBeenCalledTimes(1);
  });
});
