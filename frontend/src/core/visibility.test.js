/**
 * Conditional visibility — FR-W-6.
 *
 * The interesting property is which way it fails. A widget that vanishes
 * because HA has not finished its first state snapshot looks like a bug and is
 * nearly impossible to diagnose from a wall panel; a widget that appears when
 * you did not expect it is obvious and fixable. So every unresolvable condition
 * resolves to *visible*, and that asymmetry is what most of these tests pin.
 */

import { describe, expect, it } from 'vitest';

import { isVisible, visibilityEntities } from './visibility.js';

const states = {
  'binary_sensor.motion': { entity_id: 'binary_sensor.motion', state: 'on', attributes: {} },
  'light.kitchen': {
    entity_id: 'light.kitchen',
    state: 'off',
    attributes: { brightness: 128, friendly_name: 'Kitchen' },
  },
  'sensor.dead': { entity_id: 'sensor.dead', state: 'unavailable', attributes: {} },
};

describe('no conditions', () => {
  it('is visible', () => {
    expect(isVisible([], states)).toBe(true);
    expect(isVisible(undefined, states)).toBe(true);
    expect(isVisible(null, states)).toBe(true);
  });

  it('is visible even for a malformed conditions value', () => {
    // A hand-edited dashboard can put anything here, and the answer to "I do
    // not understand this rule" must not be "hide the widget forever".
    expect(isVisible('on', states)).toBe(true);
    expect(isVisible({ entity_id: 'light.kitchen' }, states)).toBe(true);
  });
});

describe('state matching', () => {
  it('shows when the state matches and hides when it does not', () => {
    const rule = [{ entity_id: 'binary_sensor.motion', state: 'on' }];
    expect(isVisible(rule, states)).toBe(true);
    expect(isVisible([{ entity_id: 'binary_sensor.motion', state: 'off' }], states)).toBe(false);
  });

  it('compares as strings, so a numeric condition still matches', () => {
    // The builder writes whatever the operator typed; `5` and `"5"` mean the
    // same thing to a person looking at a dashboard.
    const numeric = { 'sensor.count': { state: 5, attributes: {} } };
    expect(isVisible([{ entity_id: 'sensor.count', state: '5' }], numeric)).toBe(true);
    expect(isVisible([{ entity_id: 'sensor.count', state: 5 }], numeric)).toBe(true);
  });

  it('negates with state_not', () => {
    expect(isVisible([{ entity_id: 'light.kitchen', state_not: 'on' }], states)).toBe(true);
    expect(isVisible([{ entity_id: 'light.kitchen', state_not: 'off' }], states)).toBe(false);
  });

  it('prefers state over state_not when a rule carries both', () => {
    // Contradictory, but a dashboard can contain it; `state` is the positive
    // statement and the one an operator means.
    const rule = [{ entity_id: 'light.kitchen', state: 'off', state_not: 'off' }];
    expect(isVisible(rule, states)).toBe(true);
  });
});

describe('attributes', () => {
  it('matches an attribute rather than the state when one is named', () => {
    expect(isVisible(
      [{ entity_id: 'light.kitchen', attribute: 'brightness', state: '128' }],
      states,
    )).toBe(true);
    expect(isVisible(
      [{ entity_id: 'light.kitchen', attribute: 'brightness', state: '200' }],
      states,
    )).toBe(false);
  });

  it('hides when the named attribute is absent and existence was the test', () => {
    expect(isVisible([{ entity_id: 'light.kitchen', attribute: 'nope' }], states)).toBe(false);
  });

  it('shows when an absent attribute is only required not to equal something', () => {
    expect(isVisible(
      [{ entity_id: 'light.kitchen', attribute: 'nope', state_not: 'x' }],
      states,
    )).toBe(true);
  });
});

describe('existence', () => {
  it('treats a bare condition as "exists and is not unavailable"', () => {
    expect(isVisible([{ entity_id: 'light.kitchen' }], states)).toBe(true);
    expect(isVisible([{ entity_id: 'sensor.dead' }], states)).toBe(false);
  });

  it('shows a widget whose entity has not arrived yet', () => {
    // The whole asymmetry: a widget that disappears during boot, before the
    // first state snapshot lands, reads as broken rather than as conditional.
    expect(isVisible([{ entity_id: 'light.not_yet', state: 'on' }], states)).toBe(true);
    expect(isVisible([{ entity_id: 'light.kitchen', state: 'on' }], {})).toBe(true);
    expect(isVisible([{ entity_id: 'light.kitchen', state: 'on' }], undefined)).toBe(true);
  });

  it('ignores a condition with no entity id rather than hiding on it', () => {
    expect(isVisible([{ state: 'on' }], states)).toBe(true);
    expect(isVisible([null], states)).toBe(true);
    expect(isVisible([{ entity_id: 42, state: 'on' }], states)).toBe(true);
  });

  it('still applies an explicit `unavailable` match', () => {
    // Wanting to show something *because* an entity is unavailable is a
    // legitimate rule — "sensor offline" banners are exactly this.
    expect(isVisible([{ entity_id: 'sensor.dead', state: 'unavailable' }], states)).toBe(true);
  });
});

describe('combining', () => {
  it('ANDs every condition', () => {
    expect(isVisible([
      { entity_id: 'binary_sensor.motion', state: 'on' },
      { entity_id: 'light.kitchen', state: 'off' },
    ], states)).toBe(true);

    expect(isVisible([
      { entity_id: 'binary_sensor.motion', state: 'on' },
      { entity_id: 'light.kitchen', state: 'on' },
    ], states)).toBe(false);
  });
});

describe('subscription scoping', () => {
  it('lists the entities a rule set depends on', () => {
    expect(visibilityEntities([
      { entity_id: 'light.kitchen', state: 'on' },
      { entity_id: 'binary_sensor.motion' },
    ])).toEqual(['light.kitchen', 'binary_sensor.motion']);
  });

  it('drops anything that is not an entity id', () => {
    expect(visibilityEntities([{ state: 'on' }, null, { entity_id: 7 }])).toEqual([]);
  });

  it('returns nothing for a malformed rule set', () => {
    expect(visibilityEntities(undefined)).toEqual([]);
    expect(visibilityEntities('light.kitchen')).toEqual([]);
  });
});
