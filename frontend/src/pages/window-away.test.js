// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { HOUSE_AFTER_MS, _resetHealth, setHaConnected } from '../core/health.js';
import { el } from '../core/dom.js';
import { readRuntimeCss } from '../../tools/runtime-css.mjs';
import { awayReason, houseGate, tileNeedsHouse } from './window-away.js';
import { installTiles } from './window-tiles.js';

const REASON = 'Home Assistant is away';

beforeEach(() => {
  vi.useFakeTimers();
  _resetHealth();
  setHaConnected(true);
});
afterEach(() => vi.useRealTimers());

/** Home Assistant unreachable for the whole wait, then (optionally) back. */
const goAway = () => {
  setHaConnected(false);
  vi.advanceTimersByTime(HOUSE_AFTER_MS);
};

/** The tiles part of a window face, with only what it reads (pages/window.js `w`). */
function board(tiles) {
  const drawn = new Map();
  const w = {
    config: { tiles },
    root: el('div'),
    tilesNode: el('div'),
    live: {
      states: {
        'light.kitchen': { state: 'on', attributes: { brightness: 153, friendly_name: 'Kitchen' } },
        'scene.movie': { state: 'unknown', attributes: {} },
        'todo.homeframe_shopping': { state: '2', attributes: {} },
      },
    },
    speakers: () => [],
    snapTick: 0,
    changed: (key, signature) => (drawn.get(key) === signature ? false : (drawn.set(key, signature), true)),
    activate: vi.fn(),
    showNote: vi.fn(),
  };
  installTiles(w);
  w.paintTiles(w.live.states);
  return w;
}

const TILES = [
  { kind: 'light', label: 'Kitchen', entities: ['light.kitchen'] },
  { kind: 'scene', label: 'Movie', entity: 'scene.movie' },
  { kind: 'page', label: 'Recipes', page: 'recipes' },
  { kind: 'entity', label: 'Shopping', entity: 'todo.homeframe_shopping' },
];

describe('which tiles need Home Assistant (#151)', () => {
  it('a tile that names one of its entities does', () => {
    for (const kind of ['light', 'cover', 'climate', 'fan', 'media', 'timer', 'entity']) {
      expect(tileNeedsHouse({ kind, entity: `${kind}.x` }), kind).toBe(true);
    }
    expect(tileNeedsHouse({ kind: 'light', entities: ['light.a', 'light.b'] })).toBe(true);
    expect(tileNeedsHouse({ kind: 'scene', entity: 'scene.movie' })).toBe(true);
    expect(tileNeedsHouse({ kind: 'camera', entity: 'camera.porch' })).toBe(true);
  });

  it('a page, a camera Homeframe reads itself, and Homeframe\'s own lists do not', () => {
    expect(tileNeedsHouse({ kind: 'page', page: 'recipes' })).toBe(false);
    expect(tileNeedsHouse({ kind: 'camera', camera: 'porch' })).toBe(false);
    expect(tileNeedsHouse({ kind: 'entity', entity: 'todo.homeframe_shopping' })).toBe(false);
    expect(tileNeedsHouse({ kind: 'entity' })).toBe(false);
    expect(tileNeedsHouse(null)).toBe(false);
  });
});

describe('a board\'s tiles while Home Assistant is away (#151)', () => {
  it('greys the tiles that need it, with the reason on them, and marks them disabled', () => {
    const w = board(TILES);
    const [light, scene] = w.tiles;
    expect(light.node.classList.contains('is-house-away')).toBe(false);
    expect(light.node.hasAttribute('aria-disabled')).toBe(false);
    expect(light.node.querySelector('.hd-win__away').hidden).toBe(true);

    goAway();
    for (const t of [light, scene]) {
      expect(t.node.classList.contains('is-house-away')).toBe(true);
      expect(t.node.getAttribute('aria-disabled')).toBe('true');
      const why = t.node.querySelector('.hd-win__away');
      expect(why.hidden).toBe(false);
      expect(why.textContent).toBe(REASON);
      // Still a button a press reaches (never `disabled`), named with its reason.
      expect(t.node.disabled).toBe(false);
      expect(t.node.textContent).toContain(REASON);
    }
    // The last value stays on the tile.
    expect(light.value.textContent).toBe('60%');
  });

  it('leaves a tile Homeframe serves itself alone', () => {
    const w = board(TILES);
    goAway();
    for (const t of w.tiles.slice(2)) {
      expect(t.node.classList.contains('is-house-away')).toBe(false);
      expect(t.node.hasAttribute('aria-disabled')).toBe(false);
      expect(t.node.querySelector('.hd-win__away').hidden).toBe(true);
      t.node.click();
    }
    expect(w.activate).toHaveBeenCalledTimes(2);
    expect(w.showNote).not.toHaveBeenCalled();
  });

  it('a press on a greyed tile says the reason and does nothing else', () => {
    const w = board(TILES);
    goAway();
    w.tiles[0].node.click();
    expect(w.activate).not.toHaveBeenCalled();
    expect(w.showNote).toHaveBeenCalledWith(REASON, 'info');
  });

  it('comes back by itself when Home Assistant does, with no state batch', () => {
    const w = board(TILES);
    goAway();
    setHaConnected(true);
    const [light] = w.tiles;
    expect(light.node.classList.contains('is-house-away')).toBe(false);
    expect(light.node.hasAttribute('aria-disabled')).toBe(false);
    expect(light.node.querySelector('.hd-win__away').hidden).toBe(true);
    light.node.click();
    expect(w.activate).toHaveBeenCalledWith(TILES[0]);
  });

  it('does not grey for a blip shorter than the pill\'s wait', () => {
    const w = board(TILES);
    setHaConnected(false);
    vi.advanceTimersByTime(HOUSE_AFTER_MS - 1000);
    w.paintTiles(w.live.states);
    expect(w.tiles[0].node.classList.contains('is-house-away')).toBe(false);
    setHaConnected(true);
    vi.advanceTimersByTime(HOUSE_AFTER_MS);
    expect(w.tiles[0].node.classList.contains('is-house-away')).toBe(false);
  });

  it('stops listening when the board goes', () => {
    const w = board(TILES);
    w.stopPower();
    goAway();
    expect(w.tiles[0].node.classList.contains('is-house-away')).toBe(false);
  });
});

describe('a card of controls that all need Home Assistant (a phone\'s Rooms, Climate)', () => {
  function card() {
    const pressed = vi.fn();
    const say = vi.fn();
    const sw = el('button', { attrs: { type: 'button', 'aria-disabled': 'false' }, on: { click: pressed } });
    const open = el('button', { attrs: { type: 'button' }, on: { click: pressed } });
    const why = awayReason();
    const node = el('section', { children: [why, open, sw] });
    document.body.append(node);
    const gate = houseGate(node, { reason: why, say });
    return { node, sw, open, why, gate, pressed, say };
  }

  it('greys, says why, and describes its controls by the reason', () => {
    const c = card();
    goAway();
    c.gate.paint();
    expect(c.node.classList.contains('is-house-away')).toBe(true);
    expect(c.why.hidden).toBe(false);
    expect(c.why.textContent).toBe(REASON);
    for (const control of [c.open, c.sw]) {
      expect(control.getAttribute('aria-disabled')).toBe('true');
      expect(control.getAttribute('aria-describedby')).toBe(c.why.id);
    }
    c.open.click();
    expect(c.pressed).not.toHaveBeenCalled();
    expect(c.say).toHaveBeenCalledWith(REASON);
  });

  it('puts every control back as it was', () => {
    const c = card();
    goAway();
    c.gate.paint();
    setHaConnected(true);
    c.gate.paint();
    expect(c.node.classList.contains('is-house-away')).toBe(false);
    expect(c.why.hidden).toBe(true);
    expect(c.open.hasAttribute('aria-disabled')).toBe(false);
    expect(c.sw.getAttribute('aria-disabled')).toBe('false');
    expect(c.open.hasAttribute('aria-describedby')).toBe(false);
    c.sw.click();
    expect(c.pressed).toHaveBeenCalledTimes(1);
    expect(c.say).not.toHaveBeenCalled();
  });
});

describe('how a greyed control looks (runtime/css/pages/window.css, phone.css)', () => {
  const css = readRuntimeCss().replace(/\/\*[\s\S]*?\*\//g, '');
  const bodies = (selector) => [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].filter((r) => r[1].trim() === selector).map((r) => r[2]).join(';');

  it('is not color alone: a dashed edge with the words, and no opacity on the text', () => {
    for (const selector of ['.hd-win__tile.is-house-away', '.hd-ph__card.is-house-away']) {
      expect(bodies(selector), selector).toMatch(/border-style:\s*dashed/);
      expect(bodies(selector), selector).not.toMatch(/opacity/);
    }
    expect(bodies('.hd-win__away[hidden]')).toMatch(/display:\s*none/);
  });

  it('moves nothing: no transition or animation of its own (reduced motion)', () => {
    const own = [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].filter((r) => /is-house-away|hd-win__away/.test(r[1]));
    expect(own.length).toBeGreaterThan(0);
    for (const [, selector, body] of own) expect(body, selector).not.toMatch(/transition|animation/);
  });
});
