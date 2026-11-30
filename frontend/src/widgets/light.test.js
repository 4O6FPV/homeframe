/**
 * The light tile's gesture and paint logic — FR-W-2.
 *
 * The light is the most-used widget on a house panel and the one with the most
 * interaction packed into a single surface: a tap toggles, a vertical drag
 * dims, and a hold opens the dimmer sheet. All three share one element, so the
 * interesting behaviour is the *discrimination* between them — and none of it
 * was covered.
 *
 * jsdom cannot lay anything out, so `getBoundingClientRect` is stubbed to a
 * real tile's height. That is honest here: the drag maths only needs a height,
 * and what is being tested is the arithmetic and the call pattern, not the
 * layout.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import lightWidget from './light.js';

const ENTITY = 'light.kitchen_main';
const TILE_HEIGHT = 200;

/**
 * jsdom implements `MouseEvent` but not `PointerEvent`, and the tile listens
 * for pointer events specifically — because a touch panel has no mouse. The
 * shim carries the two fields the widget reads (`pointerId` and the client
 * coordinates `MouseEvent` already provides) and nothing else.
 */
class TestPointerEvent extends MouseEvent {
  constructor(type, init = {}) {
    super(type, init);
    this.pointerId = init.pointerId ?? 1;
  }
}
const pointer = (type, init) => new TestPointerEvent(type, { bubbles: true, ...init });

function makeCtx(overrides = {}) {
  return {
    config: { entity_id: ENTITY },
    state: {
      entity_id: ENTITY,
      state: 'on',
      attributes: { friendly_name: 'Kitchen Main', brightness: 128 },
    },
    states: {},
    actions: {},
    callService: vi.fn().mockResolvedValue({}),
    notify: vi.fn(),
    ...overrides,
  };
}

function render(ctx = makeCtx()) {
  // `_ctx` is deliberately not reassigned here: `createTile` already puts the
  // live context on the element, and the light *replaces* it with a copy that
  // maps hold to the dimmer. Overwriting it in the test would quietly undo the
  // very wiring one of these tests checks.
  const root = lightWidget.render(ctx);
  root.getBoundingClientRect = () => ({
    height: TILE_HEIGHT, width: 300, top: 0, left: 0, right: 300, bottom: TILE_HEIGHT,
  });
  root.setPointerCapture = vi.fn();
  document.body.append(root);
  return root;
}

/** A pointer gesture: down at `from`, moved to `to`, released. */
function drag(root, { fromY, toY, fromX = 50, toX = 50, release = true }) {
  root.dispatchEvent(pointer('pointerdown', {
    clientY: fromY, clientX: fromX, bubbles: true, pointerId: 1,
  }));
  root.dispatchEvent(pointer('pointermove', {
    clientY: toY, clientX: toX, bubbles: true, pointerId: 1,
  }));
  if (release) {
    root.dispatchEvent(pointer('pointerup', {
      clientY: toY, clientX: toX, bubbles: true, pointerId: 1,
    }));
  }
}

const brightnessCalls = (ctx) =>
  ctx.callService.mock.calls.filter(([, service]) => service === 'turn_on');

beforeEach(() => {
  document.body.replaceChildren();
  vi.useRealTimers();
});

describe('rendering', () => {
  it('paints the fill to the entity brightness, and says it in the state line', () => {
    const root = render();
    // 128/255 is 50%.
    expect(root.querySelector('.hd-light__fill').style.height).toBe('50%');
    // The artifact's lights tile voice: brightness in the state line, not a
    // poster number in the corner. No percent overlay exists any more.
    expect(root.querySelector('.hd-tile__value').textContent).toBe('On · 50%');
    expect(root.querySelector('.hd-light__percent')).toBeNull();
  });

  it('reads a light that is on with no brightness as full, not as zero', () => {
    // A non-dimmable light reports no `brightness`. Showing 0% would say it is
    // off, which is the opposite of the truth.
    const ctx = makeCtx({
      state: { entity_id: ENTITY, state: 'on', attributes: { friendly_name: 'Porch' } },
    });
    const root = render(ctx);
    expect(root.querySelector('.hd-light__fill').style.height).toBe('100%');
  });

  it('paints an off light empty whatever brightness it last reported', () => {
    const ctx = makeCtx({
      state: { entity_id: ENTITY, state: 'off', attributes: { brightness: 200 } },
    });
    const root = render(ctx);
    expect(root.querySelector('.hd-light__fill').style.height).toBe('0%');
    expect(root.classList.contains('is-on')).toBe(false);
  });

  it('hides the percentage when the config asks it to', () => {
    const ctx = makeCtx({ config: { entity_id: ENTITY, show_percentage: false } });
    const root = render(ctx);
    expect(root.querySelector('.hd-tile__value').textContent).toBe('On');
  });

  it('announces name and brightness, so the tile is readable without sight', () => {
    const root = render();
    expect(root.getAttribute('aria-label')).toBe('Kitchen Main, 50%');
  });

  it('announces "off" rather than a percentage when off', () => {
    const ctx = makeCtx({
      state: { entity_id: ENTITY, state: 'off', attributes: { friendly_name: 'Kitchen Main' } },
    });
    expect(render(ctx).getAttribute('aria-label')).toBe('Kitchen Main, off');
  });
});

describe('drag to dim', () => {
  it('ignores movement under the threshold, so a shaky tap is still a tap', () => {
    const ctx = makeCtx();
    const root = render(ctx);
    drag(root, { fromY: 100, toY: 96 });
    expect(brightnessCalls(ctx)).toHaveLength(0);
  });

  it('dims upward: dragging up raises brightness', () => {
    const ctx = makeCtx();
    const root = render(ctx);
    // 50px up on a 200px tile is +25 percentage points from 50%.
    drag(root, { fromY: 150, toY: 100 });

    const [[domain, service, payload]] = brightnessCalls(ctx);
    expect(domain).toBe('light');
    expect(service).toBe('turn_on');
    expect(payload.target).toEqual({ entity_id: ENTITY });
    // 75% of 255.
    expect(payload.serviceData.brightness).toBe(191);
  });

  it('dims downward: dragging down lowers brightness', () => {
    const ctx = makeCtx();
    const root = render(ctx);
    drag(root, { fromY: 100, toY: 150 });
    const [[, , payload]] = brightnessCalls(ctx);
    expect(payload.serviceData.brightness).toBe(64); // 25%
  });

  it('never sends zero — a drag to the floor dims, it does not switch off', () => {
    const ctx = makeCtx();
    const root = render(ctx);
    drag(root, { fromY: 100, toY: 400 });
    const [[, , payload]] = brightnessCalls(ctx);
    expect(payload.serviceData.brightness).toBeGreaterThan(0);
  });

  it('clamps at full rather than overshooting', () => {
    const ctx = makeCtx();
    const root = render(ctx);
    drag(root, { fromY: 300, toY: -200 });
    const [[, , payload]] = brightnessCalls(ctx);
    expect(payload.serviceData.brightness).toBe(255);
  });

  it('paints locally at frame rate while the call is rate-limited', () => {
    const ctx = makeCtx();
    const root = render(ctx);
    root.dispatchEvent(pointer('pointerdown', {
      clientY: 150, clientX: 50, bubbles: true, pointerId: 1,
    }));
    for (let y = 148; y >= 100; y -= 4) {
      root.dispatchEvent(pointer('pointermove', {
        clientY: y, clientX: 50, bubbles: true, pointerId: 1,
      }));
    }
    // Every move repainted; only the leading edge of the window called out.
    expect(root.querySelector('.hd-light__fill').style.height).toBe('75%');
    expect(brightnessCalls(ctx).length).toBeLessThanOrEqual(2);
  });

  it('sends the released value immediately rather than the last throttled one', () => {
    const ctx = makeCtx();
    const root = render(ctx);
    root.dispatchEvent(pointer('pointerdown', {
      clientY: 150, clientX: 50, bubbles: true, pointerId: 1,
    }));
    root.dispatchEvent(pointer('pointermove', {
      clientY: 130, clientX: 50, bubbles: true, pointerId: 1,
    }));
    root.dispatchEvent(pointer('pointermove', {
      clientY: 50, clientX: 50, bubbles: true, pointerId: 1,
    }));
    root.dispatchEvent(pointer('pointerup', {
      clientY: 50, clientX: 50, bubbles: true, pointerId: 1,
    }));

    // The light has to settle where the finger left it: 100% here, not the 60%
    // the first (unthrottled) sample carried.
    const last = brightnessCalls(ctx).at(-1);
    expect(last[2].serviceData.brightness).toBe(255);
  });

  it('suppresses the tap that a drag would otherwise also fire', () => {
    const ctx = makeCtx();
    const root = render(ctx);
    drag(root, { fromY: 150, toY: 100 });

    const click = new MouseEvent('click', { bubbles: true, cancelable: true });
    root.dispatchEvent(click);
    expect(click.defaultPrevented).toBe(true);
  });

  it('lets a real tap through', () => {
    const ctx = makeCtx();
    const root = render(ctx);
    root.dispatchEvent(pointer('pointerdown', {
      clientY: 100, clientX: 50, bubbles: true, pointerId: 1,
    }));
    root.dispatchEvent(pointer('pointerup', {
      clientY: 100, clientX: 50, bubbles: true, pointerId: 1,
    }));

    const click = new MouseEvent('click', { bubbles: true, cancelable: true });
    root.dispatchEvent(click);
    expect(click.defaultPrevented).toBe(false);
  });

  it('abandons the gesture on pointercancel without sending anything more', () => {
    const ctx = makeCtx();
    const root = render(ctx);
    root.dispatchEvent(pointer('pointerdown', {
      clientY: 150, clientX: 50, bubbles: true, pointerId: 1,
    }));
    root.dispatchEvent(pointer('pointermove', {
      clientY: 100, clientX: 50, bubbles: true, pointerId: 1,
    }));
    const before = brightnessCalls(ctx).length;
    root.dispatchEvent(pointer('pointercancel', { bubbles: true, pointerId: 1 }));
    // A cancelled gesture is a system interruption — a phone call, a scroll
    // handoff — and must not commit a brightness the user did not choose.
    expect(brightnessCalls(ctx)).toHaveLength(before);
  });

  it('does nothing at all when the entity is unavailable', () => {
    const ctx = makeCtx({
      state: { entity_id: ENTITY, state: 'unavailable', attributes: {} },
    });
    const root = render(ctx);
    drag(root, { fromY: 150, toY: 100 });
    expect(brightnessCalls(ctx)).toHaveLength(0);
  });

  it('does not bind the gesture when drag_to_dim is off', () => {
    const ctx = makeCtx({ config: { entity_id: ENTITY, drag_to_dim: false } });
    const root = render(ctx);
    drag(root, { fromY: 150, toY: 100 });
    expect(brightnessCalls(ctx)).toHaveLength(0);
  });

  it('a held board defaults the gesture off — the phone axis belongs to scroll (RUNTIME-FIX #2)', () => {
    // No config, but the board is held: a full-width tile must not own the
    // vertical swipe. Dimming lives behind hold (the detail dial).
    const ctx = makeCtx({ held: true });
    const root = render(ctx);
    drag(root, { fromY: 150, toY: 100 });
    expect(brightnessCalls(ctx)).toHaveLength(0);
    // And it does not advertise a gesture it does not have (RUNTIME-FIX #9).
    expect(root.classList.contains('has-drag')).toBe(false);
  });

  it('a held board still lets an author opt drag-to-dim back in', () => {
    const ctx = makeCtx({ held: true, config: { entity_id: ENTITY, drag_to_dim: true } });
    const root = render(ctx);
    drag(root, { fromY: 150, toY: 100 });
    expect(brightnessCalls(ctx).length).toBeGreaterThan(0);
    // Opted in, so the tile is stamped and takes the pan-x hint (CSS).
    expect(root.classList.contains('has-drag')).toBe(true);
  });

  it('a wall tile is unchanged: armed by default and hinted (RUNTIME-FIX #9)', () => {
    const root = render(makeCtx());
    expect(root.classList.contains('has-drag')).toBe(true);
  });

  it('drag_to_dim: false carries no hint, so the face does not lie (RUNTIME-FIX #9)', () => {
    const root = render(makeCtx({ config: { entity_id: ENTITY, drag_to_dim: false } }));
    expect(root.classList.contains('has-drag')).toBe(false);
  });

  it('does not let an incoming state update fight the finger', () => {
    const ctx = makeCtx();
    const root = render(ctx);
    root.dispatchEvent(pointer('pointerdown', {
      clientY: 150, clientX: 50, bubbles: true, pointerId: 1,
    }));
    root.dispatchEvent(pointer('pointermove', {
      clientY: 100, clientX: 50, bubbles: true, pointerId: 1,
    }));

    // HA echoes the *old* brightness while the drag is still in flight.
    lightWidget.update(root, { ...ctx, state: {
      ...ctx.state, attributes: { ...ctx.state.attributes, brightness: 26 },
    } });

    expect(root.querySelector('.hd-light__fill').style.height).toBe('75%');
  });
});

describe('tap', () => {
  /* Through the real path — pointerdown, pointerup, wireActions, runAction,
   * toggleEntity — because the old widget-level `onAction` these tests called
   * was wired to nothing: it passed here and was unreachable from a finger.
   * The renderer stamps `ctx.element` after mount and before every update;
   * the second update below is that step. */
  function tapped(ctx) {
    const root = render(ctx);
    lightWidget.update(root, { ...ctx, element: root });
    root.dispatchEvent(pointer('pointerdown', {
      clientY: 150, clientX: 50, bubbles: true, pointerId: 1,
    }));
    root.dispatchEvent(pointer('pointerup', {
      clientY: 150, clientX: 50, bubbles: true, pointerId: 1,
    }));
    return root;
  }

  it('toggles, and the tile flips before the house answers (FR-HA-4)', () => {
    let resolve;
    const ctx = makeCtx({
      state: { entity_id: ENTITY, state: 'off', attributes: {} },
      callService: vi.fn().mockReturnValue(new Promise((r) => { resolve = r; })),
    });
    const root = tapped(ctx);

    expect(ctx.callService).toHaveBeenCalledWith('light', 'toggle', {
      target: { entity_id: ENTITY },
    });
    // The whole round trip is tap → backend → HA → state push → 50ms flush;
    // the face must not sit dark through it.
    expect(root.classList.contains('is-on')).toBe(true);
    expect(root.classList.contains('is-optimistic')).toBe(true);
    resolve({});
  });

  it('snaps back when the house refuses', async () => {
    const notify = vi.fn();
    const ctx = makeCtx({
      state: { entity_id: ENTITY, state: 'off', attributes: {} },
      callService: vi.fn().mockRejectedValue(new Error('nope')),
      notify,
    });
    const root = tapped(ctx);
    await vi.waitFor(() => {
      if (!notify.mock.calls.length) throw new Error('not settled');
    });
    expect(root.classList.contains('is-on')).toBe(false);
    expect(root.classList.contains('is-error')).toBe(true);
  });

  it('does nothing without an entity', () => {
    const ctx = makeCtx({ config: {}, state: null });
    tapped(ctx);
    expect(ctx.callService).not.toHaveBeenCalled();
  });
});

describe('hold opens the dimmer', () => {
  it('makes hold open the dimmer rather than more-info by default', () => {
    // Hold is more-info everywhere else; on a dimmable light the dimmer is what
    // you actually reached for, and more-info stays available on double-tap.
    const root = render();
    expect(root._ctx?.actions?.hold).toEqual({ action: 'dimmer' });
  });

  it('leaves an explicitly configured hold action alone', () => {
    const ctx = makeCtx({ actions: { hold: { action: 'more-info' } } });
    const root = render(ctx);
    expect(root._ctx?.actions?.hold).toEqual({ action: 'more-info' });
  });

  it('exposes the opener the action layer calls, and it opens the detail screen', () => {
    // The dimmer sheet is gone: a sheet caps its height at half the panel,
    // which is exactly where a colour wheel does not fit.
    const root = render();
    expect(typeof root._openDimmer).toBe('function');
    root._openDimmer();
    expect(document.querySelector('.hd-detail')).not.toBeNull();
    expect(document.querySelector('.hd-ring')).not.toBeNull();
  });
});

