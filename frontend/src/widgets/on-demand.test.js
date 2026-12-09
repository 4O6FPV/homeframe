/**
 * A board widget whose code loads on demand (./on-demand.js): the registry's
 * entry stands in with the widget's own empty tile until the part is in, then
 * is the widget itself.
 */
import { describe, expect, it, vi } from 'vitest';

import { createTile } from './base.js';
import { onDemandWidget } from './on-demand.js';

const META = {
  type: 'later',
  displayName: 'Later',
  category: 'system',
  defaultSize: { w: 8, h: 6 },
  minSize: { w: 4, h: 3 },
  configSchema: [],
};

/** A part that arrives when the test says so, and the widget in it. */
function setup() {
  let module = null;
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const destroyed = vi.fn();
  const real = {
    render: vi.fn((ctx) => {
      const { root } = createTile(ctx, { subject: 'none', header: false, extraClass: ['hd-real'] });
      root._face = { name: 'the face' };
      root._destroy = destroyed;
      return root;
    }),
    update: vi.fn(),
  };
  const part = {
    get loaded() { return module; },
    load: () => gate.then(() => module),
  };
  const arrive = async () => {
    module = { widget: real };
    release();
    await gate;
    await Promise.resolve();
  };
  const widget = onDemandWidget({
    meta: META,
    part,
    pick: (loaded) => loaded.widget,
    tile: { subject: 'none', header: false, extraClass: ['hd-tile--has-controls', 'hd-standin'] },
    mark: (root) => { root.dataset.marked = 'true'; },
  });
  return { widget, real, arrive, destroyed };
}

const ctx = (extra = {}) => ({ config: {}, states: {}, ...extra });

describe('a widget loaded on demand', () => {
  it('keeps the registry entry', () => {
    const { widget } = setup();
    for (const [key, value] of Object.entries(META)) expect(widget[key]).toEqual(value);
  });

  it('draws its own empty tile first, then becomes the widget once its code is in', async () => {
    const { widget, real, arrive } = setup();
    const host = document.createElement('div');
    const standIn = widget.render(ctx());
    host.append(standIn);
    expect(standIn.classList.contains('hd-standin')).toBe(true);
    expect(standIn.classList.contains('hd-tile--has-controls')).toBe(true);
    expect(standIn.dataset.marked).toBe('true');
    expect(real.render).not.toHaveBeenCalled();
    await arrive();
    const page = host.firstElementChild;
    expect(page).not.toBe(standIn);
    expect(page.classList.contains('hd-real')).toBe(true);
    expect(standIn._face).toBe(page._face);
    // Once it is in, the board draws the widget itself, at once.
    const again = widget.render(ctx());
    expect(again.classList.contains('hd-real')).toBe(true);
  });

  it('builds the widget from the newest context it was handed while it waited', async () => {
    const { widget, real, arrive } = setup();
    const host = document.createElement('div');
    const first = ctx({ states: { a: 1 } });
    const newer = ctx({ states: { a: 2 } });
    const standIn = widget.render(first);
    host.append(standIn);
    widget.update(standIn, newer);
    expect(real.update).not.toHaveBeenCalled();
    await arrive();
    expect(real.render).toHaveBeenCalledWith(newer);
  });

  it('passes every later update on to the widget, through the tile the board still holds', async () => {
    const { widget, real, arrive } = setup();
    const host = document.createElement('div');
    const standIn = widget.render(ctx());
    host.append(standIn);
    await arrive();
    const next = ctx({ states: { a: 3 } });
    widget.update(standIn, next);
    expect(real.update).toHaveBeenCalledWith(host.firstElementChild, next);
    // And a widget drawn after its code came is updated as itself.
    const direct = widget.render(ctx());
    widget.update(direct, next);
    expect(real.update).toHaveBeenLastCalledWith(direct, next);
  });

  it('lets go of the widget with the tile the board holds', async () => {
    const { widget, arrive, destroyed } = setup();
    const host = document.createElement('div');
    const standIn = widget.render(ctx());
    host.append(standIn);
    await arrive();
    standIn._destroy();
    expect(destroyed).toHaveBeenCalledTimes(1);
  });

  it('a stand-in let go before the code came is never swapped', async () => {
    const { widget, real, arrive } = setup();
    const host = document.createElement('div');
    const standIn = widget.render(ctx());
    host.append(standIn);
    standIn._destroy();
    await arrive();
    expect(host.firstElementChild).toBe(standIn);
    expect(real.render).not.toHaveBeenCalled();
  });
});
