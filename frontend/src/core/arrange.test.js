import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

import { MAX_COPIES, PHONE_GLASS, SHAPES, applyArrange, arrangeConfig, copyKey, decide, expandTiles, glassOf, hasLayer, outsideTime, resolveArrange, ruleEntities, shapeOf, tileKeys } from './arrange.js';

/* The server's cases (backend/tests/unit/test_arrange.py reads the same file):
 * a wall and the e-ink picture the server draws decide alike. */
const CASES = JSON.parse(readFileSync(resolve(import.meta.dirname, '../../../backend/tests/fixtures/arrange_cases.json'), 'utf8'));

const at = (hhmm) => {
  const [h, m] = hhmm.split(':').map(Number);
  return new Date(2026, 11, 2, h, m);
};

describe('arrange: the shared cases', () => {
  it.each(CASES.keys)('keys tiles as the server does', (c) => {
    expect(tileKeys(c.tiles)).toEqual(c.keys);
  });
  it.each(CASES.apply)('$name', (c) => {
    const out = applyArrange(c.tiles, c.arrange);
    expect(out.map((t) => t.label)).toEqual(c.labels);
    if (c.sizes) expect(out.map((t) => t.size ?? null)).toEqual(c.sizes);
    if (c.whens) expect(out.map((t) => t.when ?? null)).toEqual(c.whens);
    if (c.keys) expect(out.map((t) => t.key)).toEqual(c.keys);
    if (c.copy_ofs) expect(out.map((t) => t.copy_of ?? null)).toEqual(c.copy_ofs);
  });
  it.each(CASES.decide)('$name', (c) => {
    expect(decide(c.when, c.states, at(c.now))).toBe(c.decide);
  });
  it.each(CASES.resolve)('resolves: $name', (c) => {
    const layer = resolveArrange(c.arrange, c.shape);
    expect(layer).toEqual(c.layer);
    if (c.tiles) expect(applyArrange(c.tiles, layer).map((t) => t.label)).toEqual(c.labels);
  });
  it.each(CASES.shape_of)('a screen of form $form, class $device_class and glass $glass is shape $shape', (c) => {
    expect(shapeOf({ form: c.form, deviceClass: c.device_class, glass: c.glass })).toBe(c.shape);
  });
});

describe('arrange: a shape\'s own arrangement (#149)', () => {
  const board = { order: ['light'], tiles: { light: { size: 'l' } } };
  it('hands back the very arrangement when no shape has its own', () => {
    expect(resolveArrange(board, 'phone')).toBe(board);
    expect(resolveArrange(board, null)).toBe(board);
    expect(resolveArrange(null, 'tv')).toBe(null);
    expect(resolveArrange(undefined, 'tv')).toBe(null);
  });
  it('never hands a screen the shapes', () => {
    const shaped = { ...board, shapes: { phone: { order: [], tiles: { light: { hidden: true } } } } };
    expect(resolveArrange(shaped, 'phone')).toEqual({ order: [], tiles: { light: { hidden: true } } });
    expect(resolveArrange(shaped, 'tv')).toEqual(board);
    expect(resolveArrange(shaped)).toEqual(board);
    // The board's layer, unresolved, is still what a screen without the server's pick draws.
    expect(arrangeConfig({ tiles: [{ kind: 'light', entity: 'light.a', label: 'L' }] }, shaped).tiles[0].size).toBe('l');
  });
  it('arranges for phones, tablets and TVs', () => {
    expect(SHAPES).toEqual(['phone', 'tablet', 'tv']);
    expect(shapeOf()).toBe(null);
  });
  it('says a phone-sized glass is one, and nothing of any other (#240)', () => {
    const win = (matches) => ({ asked: [], matchMedia(query) { this.asked.push(query); return { matches }; } });
    const phone = win(true);
    expect(glassOf(phone)).toBe('phone');
    expect(phone.asked).toEqual([PHONE_GLASS]);
    expect(glassOf(win(false))).toBe(null);
    expect(glassOf({})).toBe(null);
    expect(glassOf({ matchMedia() { throw new Error('no'); } })).toBe(null);
  });
  it('reads the rule entities of every shape\'s layer', () => {
    const shaped = {
      tiles: { light: { when: { entity: 'input_boolean.guests', state: 'on' } } },
      shapes: { tv: { tiles: { light: { when: { presence: 'home', people: ['person.alex'] } } } } },
    };
    expect(ruleEntities(shaped).sort()).toEqual(['input_boolean.guests', 'person.alex']);
  });
});

describe('arrange: no layer is no change', () => {
  it('hands back the very config', () => {
    const config = { tiles: [{ kind: 'light', entity: 'light.a' }] };
    expect(arrangeConfig(config, null)).toBe(config);
    expect(arrangeConfig(config, { order: [], tiles: {} })).toBe(config);
    expect(hasLayer(undefined)).toBe(false);
  });
  it('arranges a copy, never the board it was given', () => {
    const config = { tiles: [{ kind: 'timer', entity: 'timer.t', label: 'T' }, { kind: 'light', entity: 'light.a', label: 'L' }] };
    const out = arrangeConfig(config, { order: ['light'], tiles: {} });
    expect(out.tiles.map((t) => t.label)).toEqual(['L', 'T']);
    expect(config.tiles.map((t) => t.label)).toEqual(['T', 'L']);
    expect('key' in config.tiles[0]).toBe(false);
  });
});

describe('arrange: a tile shown twice (#149)', () => {
  const tiles = [{ kind: 'camera', camera: 'front_door', label: 'Front door' }, { kind: 'light', entity: 'light.a', label: 'Lights' }];
  it('is its tile again under its own key, never written on the board', () => {
    const layer = { copies: { 'camera:front_door~2': 'camera:front_door' } };
    expect(hasLayer(layer)).toBe(true);
    expect(expandTiles(tiles, layer).map((x) => [x.key, x.copyOf])).toEqual([
      ['camera:front_door', null], ['camera:front_door~2', 'camera:front_door'], ['light', null],
    ]);
    const [first, second] = arrangeConfig({ tiles }, layer).tiles;
    expect(second).toEqual({ ...tiles[0], key: 'camera:front_door~2', copy_of: 'camera:front_door' });
    expect('copy_of' in first).toBe(false);
    expect('key' in tiles[0]).toBe(false);
  });
  it('without copies expands to the tiles and their keys', () => {
    expect(expandTiles(tiles, null).map((x) => x.key)).toEqual(tileKeys(tiles));
    expect(expandTiles(tiles, { order: ['light'], tiles: {} }).every((x) => x.copyOf === null)).toBe(true);
  });
  it('names a new copy with the first key that is free', () => {
    expect(copyKey('light', ['light'])).toBe('light~2');
    expect(copyKey('light', ['light', 'light~2', 'light~4'])).toBe('light~3');
    expect(MAX_COPIES).toBe(8);
  });
  it('reads a copy\'s rule entities like any tile\'s', () => {
    const layer = { tiles: { 'light~2': { when: { entity: 'input_boolean.guests', state: 'on' } } }, copies: { 'light~2': 'light' } };
    expect(ruleEntities(layer)).toEqual(['input_boolean.guests']);
  });
});

describe('arrange: helpers', () => {
  it('names every entity a rule reads', () => {
    const layer = { tiles: {
      a: { when: { entity: 'input_boolean.guests', state: 'on' } },
      b: { when: { presence: 'home', people: ['person.alex'] } },
      c: { when: { presence: 'room', sensors: ['binary_sensor.k'] } },
    } };
    expect(ruleEntities(layer).sort()).toEqual(['binary_sensor.k', 'input_boolean.guests', 'person.alex']);
  });
  it('says when a time window is closed', () => {
    expect(outsideTime({ after: '18:00', before: '23:00' }, at('12:00'))).toBe(true);
    expect(outsideTime({ after: '18:00', before: '23:00' }, at('19:00'))).toBe(false);
    expect(outsideTime({ entity: 'x.y' }, at('12:00'))).toBe(false);
  });
});
