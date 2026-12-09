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

/* A house without Home Assistant has no rooms and no person entities: the edge
 * house threw on it before the board was drawn (#116). */
describe('a house of its own on the edge house', () => {
  it('keeps the board it has: no rooms, no person entities, no sensor lines', async () => {
    const { BOARDS, edgeBoard } = await import('../harness/crawl-fixtures.js');
    const board = edgeBoard(BOARDS.standalone);
    expect(board.config.rooms).toBeUndefined();
    expect(board.config.people).toBeUndefined();
    expect(board.config.lines).toBeUndefined();
    expect(board.config.calendars).toEqual(BOARDS.standalone.config.calendars);
    // Its household, and the edge house's names beside it.
    const names = board.people().map((p) => p.name);
    expect(names.slice(0, 3)).toEqual(['Alex', 'Sam', 'Mia']);
    expect(names).toContain('سارة');
    expect(names.length).toBeGreaterThan(3);
    // The phone's family board is the same house.
    expect(() => edgeBoard(BOARDS['pocket-family'])).not.toThrow();
  });

  it('still gives a house with rooms its long room, its people and its lines', async () => {
    const { BOARDS, edgeBoard } = await import('../harness/crawl-fixtures.js');
    const board = edgeBoard(BOARDS.kitchen);
    expect(board.config.rooms.length).toBe(BOARDS.kitchen.config.rooms.length + 3);
    expect(board.config.people.entities).toContain('person.edge_0');
    expect(board.config.lines).toHaveLength(2);
  });

  it('answers with events on its own calendars, in their colors, where it may edit', async () => {
    const { apiFor, BOARDS, edgeApi, edgeBoard, standaloneApi } = await import('../harness/crawl-fixtures.js');
    const board = edgeBoard(BOARDS.standalone);
    const api = edgeApi(apiFor(standaloneApi()), board);
    const events = await api.getCalendarEvents();
    expect(events).toHaveLength(30);
    expect(events.every((e) => board.config.calendars.includes(e.entity_id) && e.colour)).toBe(true);
    expect((await api.getCalendarEditable()).events).toBe(events);
    // What the edge house does not answer is still the house's own.
    expect(await api.countdowns()).toHaveLength(2);
    // A house with Home Assistant: the family's calendar, as before.
    const ha = await edgeApi(apiFor(), edgeBoard(BOARDS.kitchen)).getCalendarEvents();
    expect(ha.every((e) => e.entity_id === 'calendar.family')).toBe(true);
  });

  it('draws', async () => {
    const { default: widget } = await import('./window.js');
    const { apiFor, BOARDS, edgeApi, edgeBoard, edgeStates, houseStates, standaloneApi } = await import('../harness/crawl-fixtures.js');
    const board = edgeBoard(BOARDS.standalone);
    const states = edgeStates(houseStates());
    const ctx = { states, config: board.config, api: edgeApi(apiFor(standaloneApi()), board) };
    const root = widget.render(ctx);
    document.body.append(root);
    widget.update?.(root, ctx);
    expect(root.isConnected).toBe(true);
    expect(root.childElementCount).toBeGreaterThan(0);
    root._destroy?.();
  });
});
