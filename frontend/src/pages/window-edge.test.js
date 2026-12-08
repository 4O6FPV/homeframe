import { describe, expect, it } from 'vitest';

import { lineWords } from './window-parts.js';

/* The edge house (harness crawl-fixtures.js edgeStates): what a real home's
 * data does to a board, kept as a test where the gate's crawl found it. */
describe('a board line says a state in words, or nothing', () => {
  const now = new Date(2026, 10, 28, 12, 0);
  it('leaves out a sensor that says nothing', () => {
    for (const state of ['None', 'none', 'unknown', 'unavailable', '', 'null', 'NaN']) {
      expect(lineWords({ state }, now)).toBe('');
    }
    expect(lineWords(undefined, now)).toBe('');
  });

  it('says a timestamp as a time, with the day when it is not today', () => {
    const later = new Date(2026, 10, 28, 18, 30);
    expect(lineWords({ state: later.toISOString(), attributes: { device_class: 'timestamp' } }, now)).toMatch(/^6:30\s?PM$/);
    const tomorrow = new Date(2026, 10, 29, 6, 0);
    expect(lineWords({ state: tomorrow.toISOString() }, now)).toMatch(/^Sun 6:00\s?AM$/);
    expect(lineWords({ state: '2026-13-99T99:99' }, now)).toBe('');
  });

  it('keeps a number\'s unit and reads a word as words', () => {
    expect(lineWords({ state: '42', attributes: { unit_of_measurement: 'min' } }, now)).toBe('42 min');
    expect(lineWords({ state: 'not_home' }, now)).toBe('Away');
    expect(lineWords({ state: 'running' }, now)).toBe('Running');
  });
});

describe('the corner holds the faces it has room for', () => {
  it('seven people on an 800 px glass: two faces and "+5", not six that run the row off the glass (#208)', async () => {
    const { default: widget } = await import('./window.js');
    const ids = Array.from({ length: 7 }, (_, i) => `person.p${i}`);
    const states = Object.fromEntries(ids.map((id) => [id, { entity_id: id, state: 'home', attributes: { friendly_name: id } }]));
    const was = window.innerWidth;
    window.innerWidth = 800;
    try {
      const root = widget.render({ states, config: { glance: 'full', tiles: [], people: { entities: ids } }, api: {} });
      document.body.append(root);
      widget.update?.(root, { states, config: { glance: 'full', tiles: [], people: { entities: ids } }, api: {} });
      const faces = [...root.querySelectorAll('.hd-win__quiet .hd-win__face')];
      expect(faces).toHaveLength(3);
      expect(faces.at(-1).textContent).toBe('+5');
      root._destroy();
    } finally {
      window.innerWidth = was;
    }
  });

  it('eight people on a wall: six faces, home first, and "+2" that opens People', async () => {
    const { default: widget } = await import('./window.js');
    const ids = Array.from({ length: 8 }, (_, i) => `person.p${i}`);
    const states = Object.fromEntries(ids.map((id, i) => [id, { entity_id: id, state: i >= 6 ? 'home' : 'not_home', attributes: { friendly_name: `P${i}` } }]));
    const root = widget.render({ states, config: { glance: 'full', tiles: [], people: { entities: ids } }, api: {} });
    document.body.append(root);
    widget.update?.(root, { states, config: { glance: 'full', tiles: [], people: { entities: ids } }, api: {} });
    const faces = [...root.querySelectorAll('.hd-win__quiet .hd-win__face')];
    expect(faces).toHaveLength(7);
    expect(faces.at(-1).textContent).toBe('+2');
    // The two at home are among those shown.
    expect(faces.slice(0, 2).every((f) => f.classList.contains('is-home'))).toBe(true);
    root._destroy();
  });
});
