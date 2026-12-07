/** An `open` directive (a voice request, #131) reaches the mounted face. */
import { describe, expect, it, vi } from 'vitest';

import { onOpenRequest, requestOpen } from './open-request.js';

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
