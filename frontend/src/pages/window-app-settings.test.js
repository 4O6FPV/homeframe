// @vitest-environment jsdom
// The house menu's "App settings" (pages/window-menu.js, core/app-bridge.js):
// someone's own Homeframe app only, never a room's screen.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetLayers } from '../core/layer.js';
import { _resetSurfaceManager } from '../core/surface-manager.js';

async function openMenu() {
  const { default: widget } = await import('./window.js');
  const root = widget.render({ states: {}, config: { tiles: [] }, callService: () => {} });
  document.body.append(root);
  root.querySelector('.hd-win__more').click();
  vi.advanceTimersByTime(1000);
  return root;
}
const entry = () => document.querySelector('[data-entry="app-settings"]');

describe('App settings in the house menu', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-04T12:00:00'));
    _resetSurfaceManager();
    _resetLayers();
    document.body.replaceChildren();
  });
  afterEach(() => {
    delete globalThis.HomeframeApp;
    vi.useRealTimers();
    document.body.replaceChildren();
  });

  it('a room\'s screen never has it: the menu is there, the entry is not', async () => {
    const root = await openMenu();
    expect(document.querySelector('[data-entry="watch"]')).not.toBeNull();
    expect(entry()).toBeNull();
    root._destroy?.();
  });

  it('someone\'s own app has it, last, and a tap asks the app for its settings', async () => {
    const openSettings = vi.fn();
    globalThis.HomeframeApp = { openSettings };
    const root = await openMenu();
    const node = entry();
    expect(node).not.toBeNull();
    expect(node.textContent).toContain('App settings');
    expect(node.parentElement.lastElementChild).toBe(node);
    node.click();
    expect(openSettings).toHaveBeenCalledTimes(1);
    root._destroy?.();
  });
});
