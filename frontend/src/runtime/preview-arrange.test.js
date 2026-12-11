import { describe, expect, it, vi } from 'vitest';

import { arrangeRemount, awayBoard, startArrangePreview } from './preview-arrange.js';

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

  it("mounts a person's phone face when the frame asks for it, the wall's own profile otherwise", () => {
    const build = (search) => {
      const mount = vi.fn();
      const rt = {
        connection: { dashboard: { id: 'kitchen' }, profile: { id: 'wall', device_class: 'pi-hdmi', scale: 2 }, states: {}, on: () => {} },
        renderer: { mount, pageId: 'home' },
        mountGate: { run: (_reason, fn) => fn() },
      };
      arrangeRemount(rt, null, search)({ order: [] });
      return mount.mock.calls[0][1];
    };
    expect(build('?draft=1&arrange=draft&face=phone')).toMatchObject({ id: 'wall', device_class: 'phone', orientation: 'portrait', scale: 1 });
    expect(build('?draft=1&arrange=draft')).toEqual({ id: 'wall', device_class: 'pi-hdmi', scale: 2 });
  });

  it("mounts a person's away face when the frame asks for it, and leaves the board as the server sent it (#240)", () => {
    const board = {
      id: 'mine',
      pages: [{ id: 'home', widgets: [
        { id: 'w', type: 'window', config: { tiles: [], phone: { context: 'home', cameras: ['front'] } } },
        { id: 'c', type: 'clock', config: {} },
      ] }],
    };
    const mount = vi.fn();
    const rt = {
      connection: { dashboard: board, profile: { id: 'wall', device_class: 'pi-hdmi' }, states: {}, on: () => {} },
      renderer: { mount, pageId: 'home' },
      mountGate: { run: (_reason, fn) => fn() },
    };
    arrangeRemount(rt, null, '?draft=1&arrange=draft&face=phone-away')({ order: ['light'] });
    const [mounted, profile] = mount.mock.calls[0];
    expect(profile).toMatchObject({ device_class: 'phone', orientation: 'portrait' });
    expect(mounted.arrange).toEqual({ order: ['light'] });
    expect(mounted.pages[0].widgets[0].config.phone).toEqual({ context: 'away', cameras: ['front'] });
    expect(mounted.pages[0].widgets[1]).toBe(board.pages[0].widgets[1]);
    // The connection's board keeps its own context: only what was mounted is the away face.
    expect(rt.connection.dashboard.pages[0].widgets[0].config.phone.context).toBe('home');
    expect(board.pages[0].widgets[0].config.phone.context).toBe('home');
  });

  it('gives a board with no phone key the away sections, and never a board that keeps the wall face', () => {
    const plain = { pages: [{ widgets: [{ type: 'window', config: { tiles: [] } }] }] };
    expect(awayBoard(plain).pages[0].widgets[0].config.phone).toEqual({ context: 'away' });
    const wall = { pages: [{ widgets: [{ type: 'window', config: { phone: false } }] }] };
    expect(awayBoard(wall).pages[0].widgets[0]).toBe(wall.pages[0].widgets[0]);
    expect(awayBoard(null)).toBe(null);
    expect(awayBoard({ id: 'x' })).toEqual({ id: 'x' });
  });

  describe('a rule added in the editor decides before it is saved (#149)', () => {
    const when = { entity: 'input_boolean.guests', state: 'on' };
    const layer = { tiles: { light: { when }, fan: { when: { presence: 'home', people: ['person.alex'] } } } };
    function runtime(states = {}) {
      const handlers = {};
      const mount = vi.fn();
      const previewWatch = vi.fn(() => true);
      const rt = {
        connection: {
          dashboard: { id: 'kitchen', arrange: null }, profile: {}, states, previewWatch,
          on: (type, fn) => { handlers[type] = fn; },
        },
        renderer: { mount, pageId: 'home' },
        mountGate: { run: (_reason, fn) => fn() },
      };
      return { rt, handlers, mount, previewWatch };
    }

    it('asks the server for the entities the posted rules read, once', () => {
      const { rt, previewWatch } = runtime({ 'person.alex': { state: 'home' } });
      const apply = arrangeRemount(rt);
      apply(layer);
      expect(previewWatch).toHaveBeenCalledTimes(1);
      expect(previewWatch.mock.calls[0][0].sort()).toEqual(['input_boolean.guests', 'person.alex']);
      apply({ ...layer, order: ['fan'] });
      expect(previewWatch).toHaveBeenCalledTimes(1);
      // Another rule, another entity: only the new one is asked.
      apply({ tiles: { ...layer.tiles, timer: { when: { entity: 'sensor.mode', state: 'party' } } } });
      expect(previewWatch).toHaveBeenLastCalledWith(['sensor.mode']);
      apply(null);
      expect(previewWatch).toHaveBeenCalledTimes(2);
    });

    it('draws the board again when a state it waited for arrives, and not for any other', () => {
      const { rt, handlers, mount } = runtime({ 'person.alex': { state: 'home' } });
      arrangeRemount(rt)(layer);
      expect(mount).toHaveBeenCalledTimes(1);
      handlers.states({ 'light.kitchen': { state: 'on' }, 'person.alex': { state: 'not_home' } });
      expect(mount).toHaveBeenCalledTimes(1);
      handlers.states({ 'input_boolean.guests': { state: 'off' } });
      expect(mount).toHaveBeenCalledTimes(2);
      // Heard once: its later changes are the tiles' own to follow.
      handlers.states({ 'input_boolean.guests': { state: 'on' } });
      expect(mount).toHaveBeenCalledTimes(2);
    });

    it('asks again on a new socket, and again when the socket was not open', () => {
      const { rt, handlers, previewWatch } = runtime();
      previewWatch.mockReturnValueOnce(false);
      const apply = arrangeRemount(rt);
      apply(layer);
      apply(layer);
      expect(previewWatch).toHaveBeenCalledTimes(2);
      handlers.hello();
      expect(previewWatch).toHaveBeenCalledTimes(3);
      expect(previewWatch.mock.calls[2][0].sort()).toEqual(['input_boolean.guests', 'person.alex']);
    });

    it('draws without asking where the connection cannot', () => {
      const { rt, mount } = runtime();
      delete rt.connection.previewWatch;
      arrangeRemount(rt)(layer);
      expect(mount).toHaveBeenCalledTimes(1);
    });
  });
});
