// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { HOUSE_AFTER_MS, _resetHealth, setHaConnected } from '../core/health.js';
import { el } from '../core/dom.js';
import { readRuntimeCss } from '../../tools/runtime-css.mjs';
import { awayReason, houseGate, sheetGate, sheetNotice, tileNeedsHouse } from './window-away.js';
import { summaryText } from '../widgets/entity-group.js';
import { createTile, tileHouseAway, updateTile } from '../widgets/base.js';
import { _resetSurfaceManager } from '../core/surface-manager.js';
import { installTiles } from './window-tiles.js';

const REASON = "Home Assistant isn't answering";

beforeEach(() => {
  vi.useFakeTimers();
  // Day, not the night face or the morning brief (test-clock.js).
  vi.setSystemTime(new Date('2026-10-28T14:00:00'));
  _resetSurfaceManager();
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

describe('a small tile says it in two words (#179)', () => {
  it('shows the short form, and keeps the sentence as its description', () => {
    const w = board([{ kind: 'light', label: 'Hall', entities: ['light.kitchen'], size: 's' }]);
    goAway();
    const { node } = w.tiles[0];
    expect(node.querySelector('.hd-win__away').textContent).toBe('Not answering');
    expect(node.getAttribute('aria-description')).toBe(REASON);
    w.tiles[0].node.click();
    expect(w.showNote).toHaveBeenCalledWith(REASON, 'info');
    setHaConnected(true);
    expect(node.hasAttribute('aria-description')).toBe(false);
  });
});

describe('a sheet whose controls are all Home Assistant\'s (#178)', () => {
  function sheet() {
    const pressed = vi.fn();
    const closed = vi.fn();
    const say = vi.fn();
    const back = el('button', { class: 'hd-win__back', attrs: { type: 'button' }, on: { click: closed } });
    const close = el('button', { class: 'hd-win__close', attrs: { type: 'button' }, on: { click: closed } });
    const toggle = el('button', { attrs: { type: 'button' }, on: { click: pressed } });
    const section = el('div', { class: 'hd-win__section', children: [toggle] });
    const body = el('div', { class: 'hd-win__sheet', children: [back, close, section] });
    const overlay = el('div', { class: 'hd-win__overlay', children: [body] });
    document.body.append(overlay);
    return { overlay, body, back, close, toggle, section, pressed, closed, say, gate: sheetGate(overlay, say) };
  }

  it('says why at its top and holds its controls, but never Back and Close', () => {
    const s = sheet();
    goAway();
    s.gate.paint();
    const why = s.body.querySelector('.hd-win__away');
    expect(why.hidden).toBe(false);
    expect(why.textContent).toBe(REASON);
    expect(why.nextElementSibling).toBe(s.section);
    expect(s.toggle.getAttribute('aria-disabled')).toBe('true');
    expect(s.toggle.getAttribute('aria-describedby')).toBe(why.id);
    expect(s.back.hasAttribute('aria-disabled')).toBe(false);
    s.toggle.click();
    expect(s.pressed).not.toHaveBeenCalled();
    expect(s.say).toHaveBeenCalledWith(REASON);
    s.back.click();
    s.close.click();
    expect(s.closed).toHaveBeenCalledTimes(2);
  });

  it('holds a row built while away, and lets everything go when Home Assistant is back', () => {
    const s = sheet();
    goAway();
    s.gate.paint();
    const later = el('button', { attrs: { type: 'button' } });
    s.section.append(later);
    s.gate.paint();
    expect(later.getAttribute('aria-disabled')).toBe('true');
    setHaConnected(true);
    s.gate.paint();
    expect(later.hasAttribute('aria-disabled')).toBe(false);
    expect(s.toggle.hasAttribute('aria-disabled')).toBe(false);
    expect(s.body.querySelector('.hd-win__away').hidden).toBe(true);
    s.toggle.click();
    expect(s.pressed).toHaveBeenCalledTimes(1);
  });
});

describe('a classic tile (widgets/base.js, #178)', () => {
  const light = { entity_id: 'light.kitchen', state: 'on', attributes: { friendly_name: 'Kitchen' } };
  const ctx = (extra = {}) => ({ config: { entity_id: 'light.kitchen' }, state: light, states: { 'light.kitchen': light }, ...extra });

  it('is held only for an entity of Home Assistant\'s, and only while it is away', () => {
    expect(tileHouseAway(ctx(), 'light.kitchen')).toBe(false);
    goAway();
    expect(tileHouseAway(ctx(), 'light.kitchen')).toBe(true);
    expect(tileHouseAway({ config: { entity_id: 'todo.homeframe_shopping' } }, 'todo.homeframe_shopping')).toBe(false);
    expect(tileHouseAway({ config: {} }, '')).toBe(false);
  });

  it('grays with the reason and is marked disabled, then is as it was', () => {
    const { root, refs } = createTile(ctx());
    const activator = refs.activator ?? root;
    expect(root.querySelector('.hd-tile__away')).toBeNull();
    goAway();
    updateTile(root, refs, ctx());
    expect(root.classList.contains('is-house-away')).toBe(true);
    expect(root.querySelector('.hd-tile__away').textContent).toBe(REASON);
    expect(activator.getAttribute('aria-disabled')).toBe('true');
    setHaConnected(true);
    updateTile(root, refs, ctx());
    expect(root.classList.contains('is-house-away')).toBe(false);
    expect(root.querySelector('.hd-tile__away')).toBeNull();
    expect(activator.getAttribute('aria-disabled')).toBe('false');
  });
});

describe('the doors\' pill does not claim "All secure" from before (#180)', () => {
  async function mount() {
    const { default: widget } = await import('./window.js');
    const { resetAlerts } = await import('../core/alerts.js');
    resetAlerts();
    const root = widget.render({
      states: { 'lock.front_door_lock': { state: 'locked', attributes: {} } },
      config: { tiles: [], locks: { entities: ['lock.front_door_lock'] } },
      api: {},
      frigate: { snapshotUrl: (c) => `/snap/${c}` },
      callService: () => {},
    });
    document.body.append(root);
    return root;
  }

  it('says the doors are unknown while Home Assistant is away, in words, and secure again when it is back', async () => {
    const root = await mount();
    expect(root.querySelector('.hd-win__pill').textContent).toBe('All secure');
    goAway();
    const pill = root.querySelector('.hd-win__pill');
    expect(pill.textContent).toBe('Doors unknown');
    expect(pill.classList.contains('is-unknown')).toBe(true);
    expect(pill.classList.contains('is-ok')).toBe(false);
    expect(pill.classList.contains('is-attention')).toBe(false);
    expect(pill.getAttribute('aria-description')).toBe(REASON);
    setHaConnected(true);
    expect(root.querySelector('.hd-win__pill').textContent).toBe('All secure');
    expect(root.querySelector('.hd-win__pill.is-ok')).not.toBeNull();
    root._destroy();
  });

  it('a blip shorter than the wait leaves it alone', async () => {
    const root = await mount();
    setHaConnected(false);
    vi.advanceTimersByTime(HOUSE_AFTER_MS - 1000);
    expect(root.querySelector('.hd-win__pill').textContent).toBe('All secure');
    setHaConnected(true);
    root._destroy();
  });
});

describe('the last places (#185)', () => {
  it('a button inside a classic tile is held, described by the reason, and a press says why', () => {
    const pressed = vi.fn();
    const notify = vi.fn();
    const inner = el('button', { attrs: { type: 'button' }, on: { click: pressed } });
    const light = { entity_id: 'light.kitchen', state: 'on', attributes: { friendly_name: 'Kitchen' } };
    const ctx = () => ({ config: { entity_id: 'light.kitchen' }, state: light, states: { 'light.kitchen': light }, notify });
    const { root, refs } = createTile(ctx(), { body: el('div', { children: [inner] }) });
    document.body.append(root);
    inner.click();
    expect(pressed).toHaveBeenCalledTimes(1);

    goAway();
    updateTile(root, refs, ctx());
    expect(inner.getAttribute('aria-disabled')).toBe('true');
    expect(inner.getAttribute('aria-describedby')).toBe(root.querySelector('.hd-tile__away').id);
    inner.click();
    expect(pressed).toHaveBeenCalledTimes(1);
    expect(notify).toHaveBeenCalledWith(REASON, 'info');

    setHaConnected(true);
    updateTile(root, refs, ctx());
    expect(inner.hasAttribute('aria-disabled')).toBe(false);
    inner.click();
    expect(pressed).toHaveBeenCalledTimes(2);
  });

  it('a tile is not held for an entity it only browses through (Watch)', () => {
    goAway();
    expect(tileHouseAway({ config: { entity_id: 'media_player.plex' } }, '')).toBe(false);
  });

  it('a classic doors tile says Unknown, not All secure, while Home Assistant is away', () => {
    const all = { total: 2, open: 0, unavailable: 0, known: 2 };
    expect(summaryText(all, { domain: 'lock' })).toBe('All secure');
    expect(summaryText(all, { domain: 'lock', away: true })).toBe('Unknown');
    expect(summaryText(all, { domain: 'binary_sensor', away: true })).toBe('Unknown');
    // Lights keep their last count: it claims nothing about safety.
    expect(summaryText({ total: 3, open: 2, unavailable: 0, known: 3 }, { away: true })).toBe('2 of 3 on');
  });

  it('a gate asks what it needs at each paint (the player bar: a speaker, not a music mode session)', () => {
    let speaker = false;
    const node = el('div', { children: [el('button', { attrs: { type: 'button' } })] });
    const gate = houseGate(node, { reason: awayReason(), needs: () => speaker });
    goAway();
    gate.paint();
    expect(node.classList.contains('is-house-away')).toBe(false);
    speaker = true;
    gate.paint();
    expect(node.classList.contains('is-house-away')).toBe(true);
    speaker = false;
    gate.paint();
    expect(node.classList.contains('is-house-away')).toBe(false);
    expect(node.querySelector('button').hasAttribute('aria-disabled')).toBe(false);
  });

  it('a notice says what will not work and holds nothing (Watch)', () => {
    const pressed = vi.fn();
    const button = el('button', { attrs: { type: 'button' }, on: { click: pressed } });
    const body = el('div', { class: 'hd-win__sheet', children: [el('button', { class: 'hd-win__close' }), button] });
    const overlay = el('div', { children: [body] });
    const notice = sheetNotice(overlay, () => 'Playing on a TV needs Home Assistant');
    notice.paint();
    expect(body.querySelector('.hd-win__away').hidden).toBe(true);
    goAway();
    notice.paint();
    expect(body.querySelector('.hd-win__away').textContent).toBe('Playing on a TV needs Home Assistant');
    button.click();
    expect(pressed).toHaveBeenCalledTimes(1);
    expect(button.hasAttribute('aria-disabled')).toBe(false);
  });

  it('in a themed window the reason is the dim ink, which every theme holds at 4.5:1 (backend themes/contrast.py)', () => {
    const css = readRuntimeCss().replace(/\/\*[\s\S]*?\*\//g, '');
    expect(css).toMatch(/:root\[data-th-window='theme'\] \.hd-win__away \{ color: var\(--hd-text-dim\); \}/);
    // And nothing fades it after that: no opacity on the reason or the grayed tile.
    for (const [, selector, body] of css.matchAll(/([^{}]+)\{([^}]*)\}/g)) {
      if (/hd-win__away|is-house-away/.test(selector)) expect(body, selector).not.toMatch(/opacity/);
    }
  });
});

describe('how a greyed control looks (runtime/css/pages/window.css, phone.css)', () => {
  const css = readRuntimeCss().replace(/\/\*[\s\S]*?\*\//g, '');
  const bodies = (selector) => [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].filter((r) => r[1].trim() === selector).map((r) => r[2]).join(';');

  it('is not color alone: a dashed edge with the words, and no opacity on the text', () => {
    for (const selector of ['.hd-win__tile.is-house-away', '.hd-ph__card.is-house-away, .hd-ph-mini.is-house-away', '.hd-tile.is-house-away', '.hd-win__pill.is-unknown']) {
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
