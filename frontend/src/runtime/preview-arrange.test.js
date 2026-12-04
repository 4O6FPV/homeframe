import { describe, expect, it, vi } from 'vitest';

import { arrangeRemount, startArrangePreview } from './preview-arrange.js';

function frame() {
  const parent = { postMessage: vi.fn() };
  const listeners = new Set();
  const win = {
    parent,
    location: { origin: 'https://home.example' },
    addEventListener: (type, fn) => listeners.add(fn),
    removeEventListener: (type, fn) => listeners.delete(fn),
  };
  const send = (data, { source = parent, origin = 'https://home.example' } = {}) => {
    for (const fn of listeners) fn({ source, origin, data });
  };
  return { win, parent, send, listeners };
}

describe('Arrange mode live preview (#121)', () => {
  it('says it is ready and applies what its framer posts', () => {
    const { win, parent, send } = frame();
    const apply = vi.fn();
    startArrangePreview({ pins: { arrange: true, draft: true }, apply, win });
    expect(parent.postMessage).toHaveBeenCalledWith({ type: 'homeframe:preview-ready' }, 'https://home.example');
    send({ type: 'homeframe:preview', arrange: { order: ['light'] } });
    expect(apply).toHaveBeenLastCalledWith({ order: ['light'] });
    send({ type: 'homeframe:preview', arrange: null });
    expect(apply).toHaveBeenLastCalledWith(null);
  });
  it('hears nobody but the same-origin page that framed it', () => {
    const { win, send } = frame();
    const apply = vi.fn();
    startArrangePreview({ pins: { arrange: true, draft: true }, apply, win });
    send({ type: 'homeframe:preview', arrange: {} }, { source: {} });
    send({ type: 'homeframe:preview', arrange: {} }, { origin: 'https://evil.example' });
    send({ type: 'homeframe:preview', phase: 'night' });
    expect(apply).not.toHaveBeenCalled();
  });
  it('is shut without the draft pin, or when not framed', () => {
    const { win } = frame();
    expect(startArrangePreview({ pins: { arrange: true, draft: false }, apply: vi.fn(), win })).toBe(null);
    expect(startArrangePreview({ pins: { arrange: true, draft: true }, apply: vi.fn(), win: { ...win, parent: null } })).toBe(null);
  });
  it('draws the board again with the arrangement, and keeps it over a hello', () => {
    const handlers = {};
    const mount = vi.fn();
    const rt = {
      connection: { dashboard: { id: 'kitchen', arrange: null }, profile: {}, states: {}, on: (type, fn) => { handlers[type] = fn; } },
      renderer: { mount, pageId: 'home' },
      mountGate: { run: (_reason, fn) => fn() },
    };
    const apply = arrangeRemount(rt);
    apply({ order: ['light'] });
    expect(mount).toHaveBeenCalledTimes(1);
    expect(mount.mock.calls[0][0].arrange).toEqual({ order: ['light'] });
    // A reconnect's hello brings the saved board back: the preview's arrangement stays on it.
    rt.connection.dashboard = { id: 'kitchen', arrange: null };
    handlers.hello();
    expect(mount).toHaveBeenCalledTimes(2);
    expect(rt.connection.dashboard.arrange).toEqual({ order: ['light'] });
  });
});
