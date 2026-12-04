// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetSurfaceManager } from '../core/surface-manager.js';
import { pinClock } from '../../test-clock.js';
import { HIDE_HOLD_MS } from './window-tiles.js';
import { quickTiles } from './window-phone.js';

/* Arrange mode on the glass (#121, core/arrange.js): the board's arrangement
 * orders, pins, hides and sizes the window's tiles, and its "only show when..."
 * rules come and go without a tile ever drawn and then taken away. */

beforeEach(() => {
  _resetSurfaceManager();
  pinClock('2026-10-28T14:00:00');
});

const TILES = [
  { kind: 'timer', entity: 'timer.oven', label: 'Timer' },
  { kind: 'light', entity: 'light.k', label: 'Lights' },
  { kind: 'media', entity: 'media_player.k', label: 'Speaker' },
  { kind: 'fan', entity: 'fan.f', label: 'Fan' },
];
const STATES = {
  'light.k': { state: 'on', attributes: { brightness: 255 } },
  'media_player.k': { state: 'idle', attributes: {} },
  'fan.f': { state: 'off', attributes: {} },
  'timer.oven': { state: 'idle', attributes: {} },
  'input_boolean.guests': { state: 'off', attributes: {} },
};

const mounted = [];
async function mount(arrange, states = STATES) {
  const { default: widget } = await import('./window.js');
  const root = widget.render({ states, config: { tiles: TILES }, dashboard: { id: 'kitchen', arrange }, callService: () => {} });
  document.body.append(root);
  mounted.push(root);
  return { root, face: root._face };
}
afterEach(() => {
  for (const root of mounted.splice(0)) {
    root._face?.destroy();
    root.remove();
  }
  vi.useRealTimers();
});

const tiles = (root) => [...root.querySelectorAll('.hd-win__tiles > .hd-win__tile')];
const shown = (root) => tiles(root).filter((t) => !t.hidden).map((t) => t.textContent.match(/^(Timer|Lights|Speaker|Fan)/)?.[1]);

describe('a board without an arrangement', () => {
  it('draws its tiles as it always did: in order, equal, all of them', async () => {
    const { root } = await mount(null);
    expect(shown(root)).toEqual(['Timer', 'Lights', 'Speaker', 'Fan']);
    expect(root.querySelector('.hd-win__tiles').classList.contains('is-sized')).toBe(false);
    expect(root.querySelector('[class*="hd-win__tile--size-"]')).toBe(null);
  });
});

describe('a board with one', () => {
  it('orders, pins first, hides and sizes', async () => {
    const { root } = await mount({
      order: ['fan:fan.f', 'media:media_player.k', 'light'],
      tiles: { light: { pinned: true, size: 'l' }, 'timer:timer.oven': { hidden: true }, 'fan:fan.f': { size: 's' } },
    });
    expect(shown(root)).toEqual(['Lights', 'Fan', 'Speaker']);
    expect(root.querySelector('.hd-win__tiles').classList.contains('is-sized')).toBe(true);
    const [lights, fan, speaker] = tiles(root);
    expect(lights.classList.contains('hd-win__tile--size-l')).toBe(true);
    expect(fan.classList.contains('hd-win__tile--size-s')).toBe(true);
    expect(speaker.className).not.toMatch(/size-/);
  });

  it('never draws a tile its rule hides: hidden from the first frame', async () => {
    const { root } = await mount({ tiles: { 'fan:fan.f': { when: { after: '18:00', before: '23:00' } } } });
    expect(shown(root)).toEqual(['Timer', 'Lights', 'Speaker']);
  });

  it('shows a tile at once when its rule holds, and waits before it goes', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'] });
    vi.setSystemTime(new Date('2026-10-28T14:00:00'));
    const when = { entity: 'input_boolean.guests', state: 'on' };
    const { root, face } = await mount({ tiles: { 'fan:fan.f': { when } } });
    expect(shown(root)).not.toContain('Fan');
    face.update({ ...STATES, 'input_boolean.guests': { state: 'on', attributes: {} } });
    expect(shown(root)).toContain('Fan');
    // Off again for a moment: a sensor blinking is not the row jumping.
    face.update({ ...STATES, 'input_boolean.guests': { state: 'off', attributes: {} } });
    expect(shown(root)).toContain('Fan');
    vi.advanceTimersByTime(HIDE_HOLD_MS + 100);
    expect(shown(root)).not.toContain('Fan');
  });

  it('keeps what it showed while the rule cannot say (Home Assistant restarting)', async () => {
    const when = { entity: 'input_boolean.guests', state: 'on' };
    const { root, face } = await mount({ tiles: { 'fan:fan.f': { when } } }, { ...STATES, 'input_boolean.guests': { state: 'on', attributes: {} } });
    expect(shown(root)).toContain('Fan');
    face.update({ ...STATES, 'input_boolean.guests': { state: 'unavailable', attributes: {} } });
    expect(shown(root)).toContain('Fan');
  });
});

describe('a phone', () => {
  it('leads its Quick grid with a pinned tile of any kind', () => {
    const config = { tiles: [{ kind: 'light', label: 'Lights', pinned: true }, { kind: 'fan', label: 'Fan' }] };
    expect(quickTiles(config).map((t) => t.label)).toEqual(['Lights', 'Fan']);
    expect(quickTiles({ tiles: [{ kind: 'light', label: 'Lights' }] })).toEqual([]);
  });
});
