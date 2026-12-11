// @vitest-environment jsdom
// The house menu's Intercom entry (pages/window-menu.js): a menu that is
// already open gains or loses it when the screen's Intercom switch changes.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetLayers } from '../core/layer.js';
import { _resetSurfaceManager } from '../core/surface-manager.js';
import { setIntercomOverview } from '../core/intercom.js';

async function openMenu() {
  const { default: widget } = await import('./window.js');
  const root = widget.render({ states: {}, config: { tiles: [] }, callService: () => {} });
  document.body.append(root);
  root.querySelector('.hd-win__more').click();
  vi.advanceTimersByTime(1000);
  return root;
}
const entry = () => document.querySelector('[data-entry="intercom"]');

describe('Intercom in an open house menu', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-04T12:00:00'));
    _resetSurfaceManager();
    _resetLayers();
    document.body.replaceChildren();
    setIntercomOverview({ can_call: false, calls: [], missed: [] });
  });
  afterEach(() => {
    setIntercomOverview({ can_call: false, calls: [], missed: [] });
    vi.useRealTimers();
    document.body.replaceChildren();
  });

  it('appears without reopening when the switch goes on, and goes when it goes off', async () => {
    const root = await openMenu();
    expect(document.querySelector('[data-entry="watch"]')).not.toBeNull();
    expect(entry()).toBeNull();

    setIntercomOverview({ can_call: true, calls: [], missed: [] });
    expect(entry()).not.toBeNull();
    expect(document.querySelector('[data-entry="watch"]')).not.toBeNull();

    const kept = entry();
    setIntercomOverview({ can_call: true, calls: [], missed: [] });
    expect(entry()).toBe(kept);

    setIntercomOverview({ can_call: false, calls: [], missed: [] });
    expect(entry()).toBeNull();
    root._destroy?.();
  });
});
