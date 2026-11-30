/**
 * The scene row.
 *
 * Most of this is the ranking, because that is the only thing the row adds over
 * a list of buttons — and because ranking that shuffles unpredictably is worse
 * than no ranking at all on a panel people navigate by memory.
 */

import { describe, expect, it, vi } from 'vitest';

import widget, { iconFor, orderScenes, stripSharedPrefix, timeScore } from './scenes.js';

const NAMES = {
  'scene.morning_start': 'Morning Start',
  'scene.movie': 'Movie Mode',
  'scene.goodnight': 'Goodnight',
  'scene.office_focus': 'Office Focus',
  'scene.plain': 'Front Porch',
};

function states() {
  return Object.fromEntries(
    Object.entries(NAMES).map(([id, name]) => [
      id,
      { entity_id: id, state: 'scening', attributes: { friendly_name: name } },
    ]),
  );
}

function ctx(overrides = {}) {
  return {
    config: { entity_ids: Object.keys(NAMES) },
    states: states(),
    callService: vi.fn(() => Promise.resolve()),
    notify: vi.fn(),
    ...overrides,
  };
}

const order = (root) => [...root.querySelectorAll('.hd-scene')].map((n) => n.dataset.entity);

describe('reading a name for a time', () => {
  it('scores a scene that belongs to now', () => {
    expect(timeScore('Morning Start', 8)).toBe(2);
    expect(timeScore('Goodnight', 23)).toBe(2);
  });

  it('pushes down a scene that belongs to a different time', () => {
    expect(timeScore('Goodnight', 8)).toBe(-1);
    expect(timeScore('Morning Start', 23)).toBe(-1);
  });

  it('leaves a scene that says nothing about time alone', () => {
    // Shuffling it somewhere arbitrary is worse than leaving it where it was
    // put — the author's order is information too.
    expect(timeScore('Front Porch', 8)).toBe(0);
    expect(timeScore('', 8)).toBe(0);
    expect(timeScore(null, 8)).toBe(0);
  });

  it('handles a window that crosses midnight', () => {
    expect(timeScore('Goodnight', 2)).toBe(2);
    expect(timeScore('Goodnight', 23)).toBe(2);
    expect(timeScore('Goodnight', 14)).toBe(-1);
  });
});

describe('ranking the row', () => {
  it('puts the likely one first', () => {
    const ranked = orderScenes(Object.keys(NAMES), states(), 8);
    expect(ranked[0].entityId).toBe('scene.morning_start');
  });

  it('sinks a wrong-time scene below one that says nothing', () => {
    // Not "Goodnight is last" — at 8am "Office Focus" is equally wrong, and
    // asserting which of two equals comes last would pin an arbitrary detail.
    // What matters is that a scene for the wrong part of the day ranks below a
    // scene with no opinion about time.
    const ranked = orderScenes(Object.keys(NAMES), states(), 8).map((s) => s.entityId);
    expect(ranked.indexOf('scene.goodnight')).toBeGreaterThan(ranked.indexOf('scene.plain'));
    expect(ranked.indexOf('scene.office_focus')).toBeGreaterThan(ranked.indexOf('scene.plain'));
  });

  it('keeps the authored order among equals', () => {
    // A panel is navigated by memory; a row that reshuffles for no reason
    // costs more than the ranking saves.
    const ids = ['scene.plain', 'scene.office_focus'];
    const ranked = orderScenes(ids, states(), 3);
    expect(ranked.map((s) => s.entityId)).toEqual(ids);
  });

  it('gives the same answer for the same hour', () => {
    const once = orderScenes(Object.keys(NAMES), states(), 19);
    const twice = orderScenes(Object.keys(NAMES), states(), 19);
    expect(once.map((s) => s.entityId)).toEqual(twice.map((s) => s.entityId));
  });
});

describe('the row', () => {
  it('names every scene it shows', () => {
    const root = widget.render(ctx());
    expect(root.textContent).toContain('Goodnight');
    expect(root.querySelectorAll('.hd-scene')).toHaveLength(5);
  });

  it('shows only as many as it was asked for', () => {
    const root = widget.render(ctx({ config: { entity_ids: Object.keys(NAMES), max: 3 } }));
    expect(root.querySelectorAll('.hd-scene')).toHaveLength(3);
  });

  it('leaves the order alone when ranking is turned off', () => {
    const root = widget.render(
      ctx({ config: { entity_ids: Object.keys(NAMES), rank_by_time: false } }),
    );
    expect(order(root)).toEqual(Object.keys(NAMES));
  });

  it('activates a scene in its own domain', () => {
    const c = ctx();
    const root = widget.render(c);
    root.querySelector('[data-entity="scene.goodnight"]').click();
    expect(c.callService).toHaveBeenCalledWith('scene', 'turn_on', {
      target: { entity_id: 'scene.goodnight' },
    });
  });

  it('runs a script in its own domain', () => {
    // `scene.turn_on` and `script.turn_on` are the same service name in two
    // domains, so the domain has to come off the entity id.
    const c = ctx({
      config: { entity_ids: ['script.bedtime'] },
      states: { 'script.bedtime': { state: 'off', attributes: { friendly_name: 'Bedtime' } } },
    });
    const root = widget.render(c);
    root.querySelector('.hd-scene').click();
    expect(c.callService).toHaveBeenCalledWith('script', 'turn_on', {
      target: { entity_id: 'script.bedtime' },
    });
  });

  it('says which one it ran', () => {
    const c = ctx();
    const root = widget.render(c);
    root.querySelector('[data-entity="scene.movie"]').click();
    return Promise.resolve().then(() => {
      expect(c.notify).toHaveBeenCalledWith('Movie Mode', 'info');
    });
  });

  it('reports a scene that would not run', async () => {
    const c = ctx({ callService: vi.fn(() => Promise.reject(new Error('gone'))) });
    const root = widget.render(c);
    root.querySelector('.hd-scene').click();
    await Promise.resolve();
    await Promise.resolve();
    expect(c.notify).toHaveBeenCalledWith('gone', 'error');
  });

  it('marks an unreachable scene rather than hiding it', () => {
    const root = widget.render(
      ctx({
        config: { entity_ids: ['scene.a'] },
        states: { 'scene.a': { state: 'unavailable', attributes: { friendly_name: 'A' } } },
      }),
    );
    expect(root.querySelector('.hd-scene').classList.contains('is-unavailable')).toBe(true);
  });

  it('does not rebuild when nothing about the row changed', () => {
    // Replacing the buttons on every state batch restarts their entry
    // animation several times a minute.
    const c = ctx();
    const root = widget.render(c);
    const first = root.querySelector('.hd-scene');
    widget.update(root, c);
    expect(root.querySelector('.hd-scene')).toBe(first);
  });

  it('copes with nothing configured', () => {
    const root = widget.render(ctx({ config: {} }));
    expect(root.querySelectorAll('.hd-scene')).toHaveLength(0);
  });
});

describe('icons', () => {
  it('gives distinct glyphs to distinct kinds of moment', () => {
    // A row of identical dots tells you nothing at a glance.
    const morning = iconFor('Morning Start');
    const movie = iconFor('Movie Mode');
    const night = iconFor('Goodnight');
    expect(new Set([morning, movie, night]).size).toBe(3);
  });

  it('still gives something to a name it does not recognise', () => {
    expect(iconFor('Front Porch')).toBeTruthy();
  });

  it('the Hue verbs each carry their own glyph', () => {
    // Energize / Dimmed / Relax / Read is the standard Hue set every room in
    // this house actually has — rendered as four identical monitors on the
    // first kitchen deploy.
    const glyphs = ['Kitchen Energize', 'Kitchen Dimmed', 'Kitchen Relax', 'Kitchen Read']
      .map(iconFor);
    expect(new Set(glyphs).size).toBe(4);
  });
});

describe('the room saying its own name', () => {
  it('drops a leading word every scene shares', () => {
    expect(stripSharedPrefix(['Kitchen Relax', 'Kitchen Dimmed', 'Kitchen Read']))
      .toEqual(['Relax', 'Dimmed', 'Read']);
  });

  it('keeps every name whole when one scene differs', () => {
    const names = ['Kitchen Relax', 'Movie Mode', 'Kitchen Read'];
    expect(stripSharedPrefix(names)).toEqual(names);
  });

  it('never strips a name down to nothing', () => {
    // "Kitchen" alone must not become an empty chip.
    const names = ['Kitchen', 'Kitchen Relax'];
    expect(stripSharedPrefix(names)).toEqual(names);
  });

  it('leaves a single scene alone', () => {
    expect(stripSharedPrefix(['Kitchen Relax'])).toEqual(['Kitchen Relax']);
  });

  it('the rendered chips wear the stripped names', () => {
    const states = {
      'scene.kitchen_relax': { entity_id: 'scene.kitchen_relax', state: 'unknown', attributes: { friendly_name: 'Kitchen Relax' } },
      'scene.kitchen_read': { entity_id: 'scene.kitchen_read', state: 'unknown', attributes: { friendly_name: 'Kitchen Read' } },
    };
    const root = widget.render({
      config: { entity_ids: Object.keys(states).map((id) => id), rank_by_time: false },
      states,
      callService: vi.fn().mockResolvedValue({}),
    });
    const labels = [...root.querySelectorAll('.hd-scene__name')].map((e) => e.textContent);
    expect(labels).toEqual(['Relax', 'Read']);
  });
});
