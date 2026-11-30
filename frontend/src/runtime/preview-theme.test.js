/**
 * The admin's theme preview (runtime/preview-theme.js): a saved theme by id,
 * a draft and the stage from the framing admin page only, and nothing at all
 * on a wall.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';

import { pinWorld, wearWorld } from '../core/world.js';
import { PREVIEW_MESSAGE, READY_MESSAGE, startThemePreview } from './preview-theme.js';

const COMPILED = {
  id: 'linen', name: 'Linen', attrs: { world: 'linen', chrome: 'outlined' }, base: {},
  stages: { day: { '--hd-bg': '#eeeeee' }, evening: {}, night: {}, resting: {} },
};

function framedWindow() {
  const listeners = [];
  const parent = { postMessage: vi.fn() };
  const win = {
    parent,
    location: { origin: 'https://home.example' },
    addEventListener: (_name, fn) => listeners.push(fn),
    removeEventListener: vi.fn(),
    setTimeout: (fn) => fn(),
    send: (data, { source = parent, origin = 'https://home.example' } = {}) => listeners.forEach((fn) => fn({ data, source, origin })),
  };
  return win;
}

afterEach(() => {
  pinWorld(null);
  wearWorld(null);
});

describe('the theme preview', () => {
  it('does nothing without a theme pin (a wall, or an ordinary load)', () => {
    const win = framedWindow();
    expect(startThemePreview({ pins: { theme: null }, win })).toBe(null);
    expect(win.parent.postMessage).not.toHaveBeenCalled();
  });

  it('wears a saved theme by id and says it is ready to its framing page', async () => {
    const win = framedWindow();
    const fetchTheme = vi.fn(async () => COMPILED);
    startThemePreview({ pins: { theme: 'linen', device: 'tv' }, win, fetchTheme });
    await Promise.resolve();
    await Promise.resolve();
    expect(fetchTheme).toHaveBeenCalledWith('linen');
    expect(document.documentElement.dataset.thWorld).toBe('linen');
    expect(document.documentElement.dataset.thDevice).toBe('tv');
    expect(win.parent.postMessage).toHaveBeenCalledWith({ type: READY_MESSAGE }, 'https://home.example');
  });

  it('keeps the pin over what the server sends later', async () => {
    const win = framedWindow();
    startThemePreview({ pins: { theme: 'linen' }, win, fetchTheme: async () => COMPILED });
    await Promise.resolve();
    await Promise.resolve();
    wearWorld({ ...COMPILED, id: 'artifact', attrs: { world: 'artifact' } });
    expect(document.documentElement.dataset.thWorld).toBe('linen');
  });

  it('takes a draft, the phase and the rest from its parent only', () => {
    const win = framedWindow();
    const theme = { setPhasePin: vi.fn() };
    const screensaver = { enter: vi.fn(), exit: vi.fn(), active: true };
    startThemePreview({ pins: { theme: 'draft' }, win, theme, screensaver, fetchTheme: vi.fn() });
    win.send({ type: PREVIEW_MESSAGE, theme: { ...COMPILED, id: 'draft', attrs: { world: 'paper' } } }, { source: {} });
    win.send({ type: PREVIEW_MESSAGE, phase: 'night' }, { origin: 'https://elsewhere.example' });
    expect(document.documentElement.dataset.thWorld).toBeUndefined();
    expect(theme.setPhasePin).not.toHaveBeenCalled();
    win.send({ type: PREVIEW_MESSAGE, theme: { ...COMPILED, id: 'draft', attrs: { world: 'paper' } }, phase: 'night', rest: true });
    expect(document.documentElement.dataset.thWorld).toBe('paper');
    expect(theme.setPhasePin).toHaveBeenCalledWith('night');
    expect(screensaver.enter).toHaveBeenCalledWith({ mode: 'clock', appearance: 'auto' });
    win.send({ type: PREVIEW_MESSAGE, phase: 'noon', rest: false });
    expect(theme.setPhasePin).toHaveBeenCalledTimes(1);
    expect(screensaver.exit).toHaveBeenCalled();
  });
});
