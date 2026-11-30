/**
 * The relative group move — the D grammar's one new arithmetic.
 *
 * The owner's spec, verbatim: "say we have 2 lights one at 0% and one at 100%
 * average 50% and we turn it to 60% well 100% would stay 100% but 0% would
 * move to 10%". The face shows one average; a drag carries every member by
 * the same delta and never flattens their differences.
 */

import { describe, expect, it } from 'vitest';

import { dimTargets, gestureTargets, groupAverage, groupLevels, lightLeaves, memberLevel, relativeTargets } from './levels.js';

const light = (brightness, state = 'on') => ({
  entity_id: 'light.x', state, attributes: brightness == null ? {} : { brightness },
});
const cover = (position, state = 'open') => ({
  entity_id: 'cover.x', state, attributes: position == null ? {} : { current_position: position },
});

describe('memberLevel — an off member is 0, not absent', () => {
  it('reads a light by brightness, off as zero, non-dimmable as full', () => {
    expect(memberLevel(light(128), 'light')).toBe(50);
    expect(memberLevel(light(null, 'off'), 'light')).toBe(0);
    expect(memberLevel(light(null, 'on'), 'light')).toBe(100);
  });

  it('reads a cover by position, and by state when it has none', () => {
    expect(memberLevel(cover(61), 'cover')).toBe(61);
    expect(memberLevel(cover(null, 'open'), 'cover')).toBe(100);
    expect(memberLevel(cover(null, 'closed'), 'cover')).toBe(0);
  });

  it('excludes the unreachable — unavailable is not "0%"', () => {
    expect(memberLevel(light(200, 'unavailable'), 'light')).toBeNull();
    expect(memberLevel(undefined, 'light')).toBeNull();
  });
});

describe('groupAverage — the one number the face shows', () => {
  it('averages off members in: one off and one full is 50', () => {
    const states = { 'light.a': light(null, 'off'), 'light.b': light(255) };
    expect(groupAverage(groupLevels(['light.a', 'light.b'], states))).toBe(50);
  });

  it('is null when nothing reports', () => {
    expect(groupAverage([])).toBeNull();
    expect(groupAverage(groupLevels(['light.a'], {}))).toBeNull();
  });
});

describe('relativeTargets — the drag moves everyone, flattens no one', () => {
  it("the owner's example: 0 and 100 at avg 50 dragged to 60 → 10 and 100", () => {
    expect(relativeTargets([['light.a', 0], ['light.b', 100]], 60)).toEqual([
      ['light.a', 10],
      ['light.b', 100],
    ]);
  });

  it('a downward drag mirrors it: to 40 → 0 (clamped) and 90', () => {
    expect(relativeTargets([['light.a', 0], ['light.b', 100]], 40)).toEqual([
      ['light.a', 0],
      ['light.b', 90],
    ]);
  });

  it('preserves the spread when nobody clamps', () => {
    expect(relativeTargets([['a', 20], ['b', 40], ['c', 60]], 50)).toEqual([
      ['a', 30], ['b', 50], ['c', 70],
    ]);
  });

  it('a single member is simply set to the target', () => {
    expect(relativeTargets([['cover.one', 30]], 75)).toEqual([['cover.one', 75]]);
  });

  it('an empty group asks for nothing', () => {
    expect(relativeTargets([], 50)).toEqual([]);
  });
});

describe('dimming moves the lit lights only (2026-11-04)', () => {
  const states = {
    'light.office_lights': { state: 'on', attributes: { entity_id: ['light.lamp', 'light.desk', 'light.ceiling'] } },
    'light.lamp': { state: 'on', attributes: { brightness: 255 } },
    'light.desk': { state: 'off', attributes: {} },
    'light.ceiling': { state: 'on', attributes: { brightness: 128 } },
    'light.dark_group': { state: 'off', attributes: { entity_id: ['light.desk'] } },
  };

  it('opens a light group to its member lights', () => {
    expect(lightLeaves(['light.office_lights', 'light.lamp'], states)).toEqual(['light.lamp', 'light.desk', 'light.ceiling']);
  });

  it('sends a dimmer to the lit members, never the dark one', () => {
    expect(dimTargets(['light.office_lights'], states)).toEqual(['light.lamp', 'light.ceiling']);
  });

  it('a room with nothing on still comes up', () => {
    expect(dimTargets(['light.dark_group'], states)).toEqual(['light.dark_group']);
  });

  it('a relative drag leaves an off light off', () => {
    expect(relativeTargets([['light.a', 0], ['light.b', 100]], 40, { litOnly: true })).toEqual([['light.b', 90]]);
  });

  it('a relative drag on an all-dark group lights them all', () => {
    expect(relativeTargets([['light.a', 0], ['light.b', 0]], 30, { litOnly: true })).toEqual([['light.a', 30], ['light.b', 30]]);
  });
});

describe('the lights one gesture dims', () => {
  it('keeps a group whose members this screen does not know, so it is not read as off', () => {
    const states = {
      'light.kitchen_lights': { state: 'on', attributes: { entity_id: ['light.bar', 'light.cab'] } },
      // A group of bulbs this screen has no state for.
      'light.bar': { state: 'on', attributes: { entity_id: ['light.bulb_1', 'light.bulb_2'] } },
      'light.cab': { state: 'off', attributes: {} },
    };
    expect(lightLeaves(['light.kitchen_lights'], states)).toEqual(['light.bar', 'light.cab']);
    expect(dimTargets(['light.kitchen_lights'], states)).toEqual(['light.bar']);
  });

  it('are chosen once per gesture and again for the next one', () => {
    let t = 0;
    let lit = ['light.bar'];
    const targets = gestureTargets(() => lit, { now: () => t });
    expect(targets()).toEqual(['light.bar']);
    // The first step lit the cabinets; the rest of the drag still dims the bar.
    lit = ['light.cab'];
    t += 250;
    expect(targets()).toEqual(['light.bar']);
    t += 250;
    expect(targets()).toEqual(['light.bar']);
    // A new touch, seconds later, looks again.
    t += 3000;
    expect(targets()).toEqual(['light.cab']);
  });
});
