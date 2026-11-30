import { describe, expect, it, vi } from 'vitest';

import { bindFullyWake } from './fully-wake.js';

describe('bindFullyWake', () => {
  it('binds motion and movement to a page handler that reports what was sensed', () => {
    const bound = {};
    const target = {};
    const fully = { bind: (event, code) => { bound[event] = code; } };
    const sensed = vi.fn();
    const unbind = bindFullyWake(sensed, { fully, target });
    expect(Object.keys(bound)).toEqual(['onMotion', 'onMovement']);
    // Fully runs the bound code as page script: run it against our target.
    new Function('window', bound.onMovement)(target);
    expect(sensed).toHaveBeenCalledWith('onMovement');
    unbind();
    new Function('window', bound.onMotion)(target);
    expect(sensed).toHaveBeenCalledTimes(1);
  });

  it('does nothing off Fully, and survives a Fully without an event', () => {
    expect(() => bindFullyWake(() => {}, { fully: undefined, target: {} })()).not.toThrow();
    const fully = { bind: (event) => { if (event === 'onMovement') throw new Error('unknown event'); } };
    expect(() => bindFullyWake(() => {}, { fully, target: {} })).not.toThrow();
  });

  it("wakes on the tablet app's homeframe-sensed event, with or without Fully", () => {
    const target = new EventTarget();
    const sensed = vi.fn();
    const unbind = bindFullyWake(sensed, { fully: undefined, target });
    target.dispatchEvent(new CustomEvent('homeframe-sensed', { detail: { kind: 'face' } }));
    expect(sensed).toHaveBeenCalledWith('face');
    unbind();
    target.dispatchEvent(new CustomEvent('homeframe-sensed', { detail: { kind: 'face' } }));
    expect(sensed).toHaveBeenCalledTimes(1);

    const both = vi.fn();
    const off = bindFullyWake(both, { fully: { bind: () => {} }, target });
    target.dispatchEvent(new CustomEvent('homeframe-sensed', { detail: {} }));
    expect(both).toHaveBeenCalledWith('sensed');
    off();
    target.dispatchEvent(new CustomEvent('homeframe-sensed', { detail: {} }));
    expect(both).toHaveBeenCalledTimes(1);
  });
});
