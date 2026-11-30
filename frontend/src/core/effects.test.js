/**
 * Effects survive dimming.
 *
 * The claim: a brightness command never restyles a light. The Govee lamp
 * answers a bare `turn_on {brightness}` by dropping its effect and going
 * white, so every brightness call re-asserts the effect already running.
 */

import { describe, expect, it } from 'vitest';

import { activeEffect, brightnessData, groupBrightnessCalls, idleEffect, isIdleEffect, memberBrightnessCalls } from './effects.js';

const lamp = (effect, state = 'on') => ({ state, attributes: { effect } });

describe('naming the effect that stops effects', () => {
  // The light detail's None chip and the swatch exclusion both need the
  // spelling this device understands as "nothing running".
  it('prefers the device’s own idle spelling from its list', () => {
    expect(idleEffect(['Solid', 'Bermuda'])).toBe('Solid');
    expect(idleEffect(['Bermuda', 'Off'])).toBe('Off');
    expect(idleEffect(['None', 'Solid'])).toBe('None');
  });

  it('falls back to HA’s generic None when the list has no idle entry', () => {
    expect(idleEffect(['Bermuda', 'Sunrise'])).toBe('None');
    expect(idleEffect([])).toBe('None');
    expect(idleEffect(undefined)).toBe('None');
  });

  it('recognises the idle spellings case-insensitively', () => {
    for (const name of ['None', 'none', 'OFF', 'Solid', ' solid ']) {
      expect(isIdleEffect(name)).toBe(true);
    }
    expect(isIdleEffect('Bermuda')).toBe(false);
    expect(isIdleEffect(undefined)).toBe(false);
  });
});

describe('reading the running effect', () => {
  it('names a real effect on a lit light', () => {
    expect(activeEffect(lamp('Pacifica'))).toBe('Pacifica');
  });

  it('treats the no-effect sentinels as nothing running', () => {
    // "None" is HA's idle value, "Solid" is WLED's; naming either would claim
    // an effect on every plain white light in the house.
    for (const sentinel of ['None', 'none', 'Off', 'Solid', 'solid', '', '  ']) {
      expect(activeEffect(lamp(sentinel))).toBeNull();
    }
  });

  it('has nothing to say about a light that is off', () => {
    expect(activeEffect(lamp('Pacifica', 'off'))).toBeNull();
    expect(activeEffect(null)).toBeNull();
    expect(activeEffect({ state: 'on', attributes: {} })).toBeNull();
  });
});

describe('one light dimming', () => {
  it('keeps the effect in the brightness call', () => {
    expect(brightnessData(lamp('Ocean'), 128)).toEqual({ brightness: 128, effect: 'Ocean' });
  });

  it('sends exactly the old payload when nothing is running', () => {
    expect(brightnessData(lamp('None'), 128)).toEqual({ brightness: 128 });
    expect(brightnessData(null, 128)).toEqual({ brightness: 128 });
  });
});

describe('a group dimming', () => {
  it('stays one bulk call when no member runs an effect', () => {
    const states = { 'light.a': lamp('None'), 'light.b': { state: 'off', attributes: {} } };
    expect(groupBrightnessCalls(['light.a', 'light.b'], states, 200)).toEqual([
      [{ brightness: 200 }, ['light.a', 'light.b']],
    ]);
  });

  it('splits per distinct effect, like the covers split per travel limit', () => {
    const states = {
      'light.a': lamp('Pacifica'),
      'light.b': lamp('None'),
      'light.c': lamp('Pacifica'),
    };
    const calls = groupBrightnessCalls(['light.a', 'light.b', 'light.c'], states, 100);
    expect(calls).toContainEqual([{ brightness: 100, effect: 'Pacifica' }, ['light.a', 'light.c']]);
    expect(calls).toContainEqual([{ brightness: 100 }, ['light.b']]);
    expect(calls).toHaveLength(2);
  });
});

describe('memberBrightnessCalls — the relative drag\u2019s fan-out', () => {
  const lit = (effect = null) => ({
    state: 'on',
    attributes: effect ? { brightness: 100, effect, effect_list: [effect] } : { brightness: 100 },
  });

  it('batches members landing on the same brightness into one call', () => {
    const calls = memberBrightnessCalls(
      [['light.a', 50], ['light.b', 50], ['light.c', 80]],
      { 'light.a': lit(), 'light.b': lit(), 'light.c': lit() },
    );
    expect(calls).toEqual([
      ['turn_on', { brightness: 128 }, ['light.a', 'light.b']],
      ['turn_on', { brightness: 204 }, ['light.c']],
    ]);
  });

  it('keeps a running effect on its own call', () => {
    const calls = memberBrightnessCalls(
      [['light.plain', 50], ['light.fx', 50]],
      { 'light.plain': lit(), 'light.fx': lit('colorloop') },
    );
    expect(calls).toEqual([
      ['turn_on', { brightness: 128 }, ['light.plain']],
      ['turn_on', { brightness: 128, effect: 'colorloop' }, ['light.fx']],
    ]);
  });

  it('zero is turn_off, never turn_on at brightness 0', () => {
    const calls = memberBrightnessCalls(
      [['light.a', 0], ['light.b', 40]],
      { 'light.a': lit(), 'light.b': lit() },
    );
    expect(calls).toEqual([
      ['turn_on', { brightness: 102 }, ['light.b']],
      ['turn_off', {}, ['light.a']],
    ]);
  });

  it('a whisper of a level still turns the light on', () => {
    // round(1% of 255) is 3; the guard matters at fractions that round to 0.
    expect(memberBrightnessCalls([['light.a', 0.1]], { 'light.a': lit() }))
      .toEqual([['turn_on', { brightness: 1 }, ['light.a']]]);
  });
});

