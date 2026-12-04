// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { offerAttention } from '../core/attention.js';
import { _resetLayers, checkLayers, layerOf } from '../core/layer.js';
import { _resetSurfaceManager, getSurfaceManager } from '../core/surface-manager.js';

/* The attention card, the note, the greeting and the track chip on their
 * layers (core/layer.js, migration step 2). At noon: the board's night face
 * leaves cards and notes out. */

async function mount() {
  const { default: widget } = await import('./window.js');
  const alertsMod = await import('../core/alerts.js');
  alertsMod.resetAlerts();
  const ctx = {
    states: { 'lock.front_door_lock': { state: 'locked', attributes: {} } },
    config: { tiles: [], locks: { entities: ['lock.front_door_lock'] } },
    api: { dismissHouseAlert: async () => {} },
    frigate: { snapshotUrl: (c) => `/snap/${c}` },
    callService: () => {},
  };
  const root = widget.render(ctx);
  document.body.append(root);
  return { root, alertsMod };
}

const critical = { rule_id: 'house:door', key: 'door', name: 'Back door open', text: 'Back door open', severity: 'critical', seconds: 0 };

describe('the attention card, the note, the greeting and the track chip on layers', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-11-27T12:00:00'));
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 16);
    _resetSurfaceManager();
    _resetLayers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('M4: a card covered by something higher is not drawn and out of reach, and comes back as it was', async () => {
    const { root, alertsMod } = await mount();
    alertsMod.setAlerts([critical]);
    vi.advanceTimersByTime(400);
    const overlay = root.querySelector('.hd-win__overlay.is-attention');
    expect(overlay).not.toBeNull();
    expect(layerOf(overlay).state).toBe('shown');
    // An alarm (or music mode, a detail screen over everything) comes over it.
    const alarm = getSurfaceManager().request({ key: 'alarm-test', layer: 'alarm' });
    vi.advanceTimersByTime(400);
    expect(overlay.isConnected).toBe(true);
    expect(overlay.classList.contains('is-covered')).toBe(true);
    expect(overlay.hasAttribute('inert')).toBe(true);
    expect(checkLayers()).toEqual([]);
    alarm.end();
    vi.advanceTimersByTime(400);
    expect(overlay.classList.contains('is-covered')).toBe(false);
    expect(overlay.classList.contains('is-under')).toBe(false);
    expect(overlay.hasAttribute('inert')).toBe(false);
    expect(checkLayers()).toEqual([]);
    root._destroy();
  });

  it('the doorbell interrupts with the door\'s camera, as a timer does (#142)', async () => {
    const { root, alertsMod } = await mount();
    alertsMod.setAlerts([{ rule_id: 'house:doorbell-front_door_doorbell', key: 'doorbell-front_door_doorbell',
      name: 'Someone is at the front door', text: 'Someone is at the front door — Doorbell',
      kind: 'doorbell', camera: 'front_door', severity: 'warning', seconds: 0, rooms: [] }]);
    vi.advanceTimersByTime(400);
    const overlay = root.querySelector('.hd-win__overlay.is-attention');
    expect(overlay).not.toBeNull();
    expect(layerOf(overlay).state).toBe('shown');
    expect(overlay.textContent).toContain('Someone is at the front door');
    expect(checkLayers()).toEqual([]);
    root._destroy();
  });

  it('a card closed goes through its layer: faded, removed, nothing transient left', async () => {
    const { root, alertsMod } = await mount();
    alertsMod.setAlerts([critical]);
    vi.advanceTimersByTime(400);
    const overlay = root.querySelector('.hd-win__overlay.is-attention');
    root._face.update?.({}, {});
    alertsMod.setAlerts([]);
    vi.advanceTimersByTime(400);
    expect(overlay.isConnected).toBe(false);
    expect(layerOf(overlay).state).toBe('detached');
    expect(checkLayers()).toEqual([]);
    root._destroy();
  });

  it('L3: a note moves out of the way of a sheet opened after it, and back once it closes', async () => {
    const { root } = await mount();
    offerAttention({ type: 'toast', message: 'Dinner is ready' });
    const line = root.querySelector('.hd-win__note');
    expect(line).not.toBeNull();
    expect(line.classList.contains('is-low')).toBe(false);
    // The house menu opens over it: the note goes to the foot of the glass.
    root.querySelector('.hd-win__more').click();
    expect(line.classList.contains('is-low')).toBe(true);
    vi.advanceTimersByTime(400);
    root.querySelector('.hd-win__overlay:not(.is-parked):not(.is-closing) .hd-win__close').click();
    expect(line.classList.contains('is-low')).toBe(false);
    // It leaves by itself, through its layer.
    vi.advanceTimersByTime(20000);
    expect(line.isConnected).toBe(false);
    expect(layerOf(line).state).toBe('detached');
    expect(checkLayers()).toEqual([]);
    root._destroy();
  });

  it('a greeting leaves through its layer, and a newer one takes its place', async () => {
    const { root } = await mount();
    offerAttention({ type: 'greet', name: 'Sam', seconds: 5 });
    vi.advanceTimersByTime(50);
    const first = root.querySelector('.hd-win__greet');
    expect(first).not.toBeNull();
    offerAttention({ type: 'greet', name: 'Alex', seconds: 5 });
    // The arbiter ends the first (replaced): it fades out through its layer.
    vi.advanceTimersByTime(500);
    expect(first.isConnected).toBe(false);
    const second = root.querySelector('.hd-win__greet');
    expect(second.textContent).toContain('Alex');
    vi.advanceTimersByTime(6000);
    expect(second.isConnected).toBe(false);
    expect(checkLayers()).toEqual([]);
    root._destroy();
  });
});
