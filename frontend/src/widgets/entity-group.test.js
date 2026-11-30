import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, describe, expect, it, vi } from 'vitest';
import widget, {
  captionFor, normaliseEntities, summarise, summaryText,
} from './entity-group.js';

/** The module's own text: the strip rung is declared in CSS, so the fit
 *  vocabulary may appear exactly once in the widget — the figure the taller
 *  card gives up. */
const source = readFileSync(
  resolve(dirname(fileURLToPath(import.meta.url)), 'entity-group.js'), 'utf8',
);

/**
 * jsdom implements `MouseEvent` but not `PointerEvent`; the gesture layer
 * listens for pointer events specifically. The shim carries only what is read.
 */
class TestPointerEvent extends MouseEvent {
  constructor(type, init = {}) {
    super(type, init);
    this.pointerId = init.pointerId ?? 1;
  }
}
const pointer = (type, init = {}) => new TestPointerEvent(type, { bubbles: true, ...init });

const COVER = {
  openState: (state) => state?.state === 'open',
};

function state(entityId, value, attributes = {}) {
  return { entity_id: entityId, state: value, attributes };
}

const press = (node) => {
  node.dispatchEvent(pointer('pointerdown', { clientX: 10, clientY: 10 }));
  node.dispatchEvent(pointer('pointerup', { clientX: 10, clientY: 10 }));
};

afterEach(() => {
  document.body.replaceChildren();
  document.querySelectorAll('.hd-detail, .hd-detail__backdrop').forEach((n) => n.remove());
});

describe('normaliseEntities', () => {
  it('accepts either config key', () => {
    expect(normaliseEntities({ entity_ids: ['light.a'] })).toEqual(['light.a']);
    expect(normaliseEntities({ entities: ['light.a'] })).toEqual(['light.a']);
  });

  it('drops anything that is not an entity id', () => {
    expect(normaliseEntities({ entity_ids: ['light.a', '', null, 42, 'noDot'] })).toEqual(['light.a']);
  });

  it('returns nothing for a missing or malformed list', () => {
    expect(normaliseEntities({})).toEqual([]);
    expect(normaliseEntities({ entity_ids: 'light.a' })).toEqual([]);
  });
});

describe('summarise', () => {
  it('counts what is on', () => {
    const states = {
      'cover.a': state('cover.a', 'open', { current_position: 100 }),
      'cover.b': state('cover.b', 'closed', { current_position: 0 }),
    };
    expect(summarise(['cover.a', 'cover.b'], states, COVER)).toMatchObject({
      total: 2, open: 1, known: 2, unavailable: 0,
    });
  });

  it('counts unavailable separately rather than as off', () => {
    const states = {
      'cover.a': state('cover.a', 'unavailable'),
      'cover.b': state('cover.b', 'open', { current_position: 60 }),
    };
    expect(summarise(['cover.a', 'cover.b'], states, COVER)).toMatchObject({
      open: 1, unavailable: 1, known: 1,
    });
  });

  it('averages every member — an off member is 0, not absent', () => {
    // The owner's arithmetic: one light dark and one at full is a group "at
    // 50%", and this same number is what the relative drag moves.
    const states = {
      'light.a': state('light.a', 'off'),
      'light.b': state('light.b', 'on', { brightness: 255 }),
    };
    expect(summarise(['light.a', 'light.b'], states, COVER).position).toBe(50);
  });

  it('reads a light brightness as a position', () => {
    const states = { 'light.a': state('light.a', 'on', { brightness: 128 }) };
    expect(summarise(['light.a'], states, COVER).position).toBe(50);
  });

  it('reports no position when nothing reports at all', () => {
    expect(summarise(['light.a'], {}, COVER).position).toBeNull();
  });
});

describe('summaryText', () => {
  it('reads as a count, because a group is rarely all one thing', () => {
    expect(summaryText({ total: 3, open: 2, unavailable: 0, known: 3 })).toBe('2 of 3 on');
  });

  it('mentions unavailable members', () => {
    expect(summaryText({ total: 3, open: 1, unavailable: 1, known: 2 })).toBe('1 of 2 on · 1 unavailable');
  });

  it('says so when the whole group is unreachable', () => {
    expect(summaryText({ total: 2, open: 0, unavailable: 2, known: 0 })).toBe('All unavailable');
  });

  it('handles an empty group', () => {
    expect(summaryText({ total: 0, open: 0, unavailable: 0, known: 0 })).toBe('No entities');
  });
});

describe('a safety strip speaks lock, not switch', () => {
  it('says All secure when nothing is open', () => {
    expect(summaryText({ total: 3, open: 0, unavailable: 0, known: 3 }, { domain: 'lock' }))
      .toBe('All secure');
  });

  it('counts what is open when something is', () => {
    expect(summaryText({ total: 3, open: 2, unavailable: 0, known: 3 }, { domain: 'binary_sensor' }))
      .toBe('2 open');
  });

  it('still names unavailable members', () => {
    expect(summaryText({ total: 3, open: 0, unavailable: 1, known: 2 }, { domain: 'lock' }))
      .toBe('All secure · 1 unavailable');
  });
});

describe('a cover opens, it does not switch on', () => {
  it('counts open blinds, and says the percentage once', () => {
    expect(summaryText(
      { total: 3, open: 2, unavailable: 0, known: 3 },
      { position: 58, domain: 'cover' },
    )).toBe('2 of 3 open · 58%');
  });

  it('says nothing after the count when everything is fully open', () => {
    expect(summaryText(
      { total: 3, open: 3, unavailable: 0, known: 3 },
      { position: 100, domain: 'cover' },
    )).toBe('3 of 3 open');
  });

  it('a light is still on, with its brightness', () => {
    expect(summaryText(
      { total: 2, open: 2, unavailable: 0, known: 2 },
      { position: 74, domain: 'light' },
    )).toBe('2 of 2 on · 74%');
  });
});

describe('the caption names the next tap', () => {
  it('a lit group offers all off; a dark one offers all on', () => {
    expect(captionFor('light', { open: 2 })).toBe('tap: all off · drag: move all');
    expect(captionFor('light', { open: 0 })).toBe('tap: all on · drag: move all');
  });

  it('covers close and open — they do not switch', () => {
    expect(captionFor('cover', { open: 3 })).toBe('tap: close all · drag: move all');
    expect(captionFor('cover', { open: 0 })).toBe('tap: open all · drag: move all');
  });

  it('drops the drag phrase where the face cannot drag (held boards)', () => {
    expect(captionFor('light', { open: 1 }, { canDrag: false })).toBe('tap: all off');
  });
});

describe('the tile (the D face)', () => {
  function ctx(overrides = {}) {
    return {
      config: { entity_ids: ['cover.a', 'cover.b'], name: 'All blinds' },
      states: {
        'cover.a': state('cover.a', 'open', { current_position: 80 }),
        'cover.b': state('cover.b', 'closed', { current_position: 0 }),
      },
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
      ...overrides,
    };
  }

  it('is a name, a count, one figure and one track — nothing per member', () => {
    const root = widget.render(ctx());
    expect(root.querySelector('.hd-inst__big').textContent).toBe('40%');
    expect(root.querySelector('.hd-group__fill').style.width).toBe('40%');
    expect(root.querySelector('.hd-group__track').style.getPropertyValue('--hd-level')).toBe('40%');
    // The old face's per-member furniture is gone: the roster and the segment
    // bars live behind the hold now (owner: "too busy").
    expect(root.querySelector('.hd-group__members')).toBeNull();
    expect(root.querySelector('.hd-group__roster')).toBeNull();
  });

  it('says the number once: the header counts, the figure carries the %', () => {
    const root = widget.render(ctx());
    expect(root.querySelector('.hd-tile__value').textContent).toBe('1 of 2 open');
  });

  it('captions the figure with what tap and drag will do', () => {
    const root = widget.render(ctx());
    expect(root.querySelector('.hd-inst__cap').textContent).toBe('tap: close all · drag: move all');
  });

  it('offers the hold hint, and drops it when there is nothing behind it', () => {
    expect(widget.render(ctx()).querySelector('.hd-tile__hint').hidden).toBe(false);
    const bare = widget.render(ctx({
      config: { entity_ids: ['cover.a'], name: 'Blind', show_individual: false },
    }));
    expect(bare.querySelector('.hd-tile__hint').hidden).toBe(true);
  });

  it('is on when any member is on', () => {
    expect(widget.render(ctx()).classList.contains('is-on')).toBe(true);
  });

  it('is not on when every member is off', () => {
    const root = widget.render(ctx({
      states: {
        'cover.a': state('cover.a', 'closed', { current_position: 0 }),
        'cover.b': state('cover.b', 'closed', { current_position: 0 }),
      },
    }));
    expect(root.classList.contains('is-on')).toBe(false);
  });

  it('survives an empty group without throwing', () => {
    const root = widget.render(ctx({ config: { entity_ids: [], name: 'Empty' } }));
    expect(root.querySelector('.hd-tile__value').textContent).toBe('No entities');
  });

  it('repaints the figure and the fill when the house moves', () => {
    const c = ctx();
    const root = widget.render(c);
    widget.update(root, {
      ...c,
      states: {
        'cover.a': state('cover.a', 'open', { current_position: 100 }),
        'cover.b': state('cover.b', 'open', { current_position: 100 }),
      },
    });
    expect(root.querySelector('.hd-group__fill').style.width).toBe('100%');
    expect(root.querySelector('.hd-inst__cap').textContent).toBe('tap: close all · drag: move all');
  });
});

describe('only a domain with a level gets the figure', () => {
  it('a lock strip grows no figure and no track', () => {
    const root = widget.render({
      config: { entity_ids: ['lock.front', 'binary_sensor.door'], name: 'Safety', group_domain: 'lock' },
      states: {
        'lock.front': state('lock.front', 'locked'),
        'binary_sensor.door': state('binary_sensor.door', 'off'),
      },
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
    });
    expect(root.querySelector('.hd-group__figure').hidden).toBe(true);
    expect(root.querySelector('.hd-group__track').hidden).toBe(true);
    // And the header line keeps the security wording.
    expect(root.querySelector('.hd-tile__value').textContent).toBe('All secure');
  });

  it('a light group keeps both', () => {
    const root = widget.render({
      config: { entity_ids: ['light.a'], name: 'Lights' },
      states: { 'light.a': state('light.a', 'on', { brightness: 255 }) },
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
    });
    expect(root.querySelector('.hd-group__figure').hidden).toBe(false);
    expect(root.querySelector('.hd-group__track').hidden).toBe(false);
  });
});

describe('a group tile backed by a stored group', () => {
  it('trusts the domain the server resolved rather than sniffing ids', () => {
    const root = widget.render({
      config: { entity_ids: ['switch.plug_a', 'switch.plug_b'], group_domain: 'switch', name: 'Plugs' },
      states: {
        'switch.plug_a': state('switch.plug_a', 'on'),
        'switch.plug_b': state('switch.plug_b', 'off'),
      },
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
    });
    // A switch group is not positional: no figure, no track.
    expect(root.querySelector('.hd-group__figure').hidden).toBe(true);
    expect(root.querySelector('.hd-tile__value').textContent).toBe('1 of 2 on');
  });

  it('renders a group whose members have gone rather than disappearing', () => {
    const root = widget.render({
      config: { entity_ids: ['light.gone'], name: 'Ghost' },
      states: {},
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
    });
    expect(root.querySelector('.hd-tile__value').textContent).toBe('All unavailable');
    expect(root.classList.contains('is-unavailable')).toBe(true);
  });
});

describe('the tap surface (Level 0)', () => {
  function litCtx(overrides = {}) {
    return {
      config: { entity_ids: ['light.a', 'light.b'], name: 'Lights' },
      states: {
        'light.a': state('light.a', 'on', { brightness: 200 }),
        'light.b': state('light.b', 'off'),
      },
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
      ...overrides,
    };
  }

  it('tapping a light group with members on turns them all off', () => {
    const c = litCtx();
    const root = widget.render(c);
    document.body.append(root);
    press(root);
    expect(c.callService).toHaveBeenCalledWith('light', 'turn_off', {
      target: { entity_id: ['light.a', 'light.b'] },
      serviceData: {},
    });
  });

  it('tapping an all-off group turns everything on', () => {
    const c = litCtx({
      states: {
        'light.a': state('light.a', 'off'),
        'light.b': state('light.b', 'off'),
      },
    });
    const root = widget.render(c);
    document.body.append(root);
    press(root);
    expect(c.callService).toHaveBeenCalledWith('light', 'turn_on', {
      target: { entity_id: ['light.a', 'light.b'] },
      serviceData: {},
    });
  });

  it('a cover group closes through the cover path, never a bare toggle', () => {
    const c = {
      config: { entity_ids: ['cover.a', 'cover.b'], name: 'Blinds' },
      states: {
        'cover.a': state('cover.a', 'open', { current_position: 100 }),
        'cover.b': state('cover.b', 'open', { current_position: 100 }),
      },
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
    };
    const root = widget.render(c);
    document.body.append(root);
    press(root);
    expect(c.callService).toHaveBeenCalledWith('cover', 'close_cover', {
      target: { entity_id: ['cover.a', 'cover.b'] },
      serviceData: {},
    });
  });

  it('an author’s own tap action still wins over the default', () => {
    const c = litCtx({
      actions: { tap: { action: 'call-service', service: 'scene.turn_on', entity_id: 'scene.movie' } },
    });
    const root = widget.render(c);
    document.body.append(root);
    press(root);
    expect(c.callService).toHaveBeenCalledWith('scene', 'turn_on', expect.objectContaining({
      target: { entity_id: 'scene.movie' },
    }));
  });

  it('survives the server sending an unset hold action as null', () => {
    // The server fills the action shape in: {tap: null, hold: null}. Spreading
    // that over the defaults erased the hold entirely.
    const c = litCtx({ actions: { tap: null, hold: null, double_tap: null } });
    const root = widget.render(c);
    document.body.append(root);
    press(root);
    expect(c.callService).toHaveBeenCalledWith('light', 'turn_off', expect.anything());
  });
});

describe('the long press opens the members', () => {
  it('opens the group screen with the master dial and every member', () => {
    vi.useFakeTimers();
    try {
      const c = {
        config: { entity_ids: ['light.a', 'light.b'], name: 'Kitchen lights' },
        states: {
          'light.a': state('light.a', 'on', { brightness: 255 }),
          'light.b': state('light.b', 'off'),
        },
        actions: {},
        callService: vi.fn().mockResolvedValue({}),
      };
      const root = widget.render(c);
      document.body.append(root);
      root.dispatchEvent(pointer('pointerdown', { clientX: 10, clientY: 10 }));
      vi.advanceTimersByTime(500);
      expect(document.querySelector('.hd-detail')).not.toBeNull();
      expect(document.querySelector('.hd-detail h2').textContent).toBe('Kitchen lights');
      expect(document.querySelectorAll('.hd-member').length).toBe(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it('does not offer the screen when individual control is off', () => {
    const root = widget.render({
      config: { entity_ids: ['light.a'], name: 'Lights', show_individual: false },
      states: { 'light.a': state('light.a', 'on') },
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
    });
    expect(root._openSheet).toBeUndefined();
  });
});

describe('the strip rung', () => {
  const blinds = () => ({
    config: { entity_ids: ['cover.a', 'cover.b'], name: 'Blinds' },
    states: {
      'cover.a': state('cover.a', 'open', { current_position: 80 }),
      'cover.b': state('cover.b', 'open', { current_position: 42 }),
    },
    actions: {},
    callService: vi.fn().mockResolvedValue({}),
  });

  it('moves the number into the header when the rung says strip', () => {
    const c = blinds();
    const root = widget.render(c);
    root.dataset.rung = 'strip';
    root._onRung({ rung: 'strip' });
    expect(root.classList.contains('is-compact')).toBe(true);
    expect(root.querySelector('.hd-tile__value').textContent).toBe('2 of 2 open · 61%');
    // And back: the card grows, the header goes quiet again.
    root.dataset.rung = 'card';
    root._onRung({ rung: 'card' });
    expect(root.classList.contains('is-compact')).toBe(false);
    expect(root.querySelector('.hd-tile__value').textContent).toBe('2 of 2 open');
  });

  it('the rung declares the strip face, and the ladder may only add to it', () => {
    /* The figure's stand-down and the track's are CSS at `[data-rung='strip']`
     * now, so nothing is discovered on a one-row card. The plan survives for
     * the cards the rung cannot cover — the tablet's 275px `card` still does
     * not fit its figure, and without a step the base ladder's only move is
     * to hide the whole body.
     *
     * The order matters: `stampRung` fires `_onRung` before the ladder, and
     * the ladder RESTORES before it re-derives. An `apply(false)` that read
     * only its own argument would take the percentage back off a strip
     * card's single line every pass. */
    const root = widget.render(blinds());
    const plan = root._fitPlan();
    expect(plan.steps.map((step) => step.tier)).toEqual(['preferred', 'preferred']);

    root.dataset.rung = 'strip';
    root._onRung({ rung: 'strip' });
    plan.steps[0].apply(false);
    expect(root.classList.contains('is-compact')).toBe(true);
    expect(root.querySelector('.hd-tile__value').textContent).toBe('2 of 2 open · 61%');

    root.dataset.rung = 'card';
    root._onRung({ rung: 'card' });
    plan.steps[0].apply(true);
    expect(root.classList.contains('is-compact')).toBe(true);
    expect(root._refs.figure.classList.contains('hd-shed')).toBe(true);
    plan.steps[0].apply(false);
    expect(root.classList.contains('is-compact')).toBe(false);
    expect(root._refs.figure.classList.contains('hd-shed')).toBe(false);
    // And that step is the ONLY place this module reaches for the fit
    // vocabulary: `.hd-shed` is loss, and the only thing here that is lost
    // is the figure.
    expect(source.match(/hd-shed/g)).toHaveLength(1);
  });
});

