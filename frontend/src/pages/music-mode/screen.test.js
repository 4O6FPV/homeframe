/**
 * Music mode's own screen lifecycle (./screen.js): built ahead on a press,
 * shown by the click, let go when the press was something else. What must
 * hold: a prepared screen is never seen or reached and is in no stack; the
 * click shows THAT screen (not a second one) and only through its layer; a
 * commit before prepare finished finishes it first; a cancel leaves nothing in
 * the document or the layers; every way in without a press opens as before.
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

// The link itself is core/lazy.js's (lazy.test.js): here, that the screen's code asks for its sheet.
vi.mock('../../core/lazy.js', async (original) => ({ ...(await original()), lazySheet: vi.fn(() => Promise.resolve()) }));

import { _resetMusicMode, setMusicMode } from '../../core/music-mode.js';
import { _resetLayers, checkLayers, layerOf } from '../../core/layer.js';
import { closeAllDetails, isDetailOpen } from '../../detail/screen.js';
import { _resetSurfaceManager, createSurfaceManager } from '../../core/surface-manager.js';
import { createMockMusicServer } from './mock.js';
import {
  _resetMusicModeScreen,
  cancelMusicMode,
  closeMusicMode,
  commitMusicMode,
  isMusicModeOpen,
  KEEP_MS,
  musicModePrepared,
  musicModeScreen,
  openMusicMode,
  prepareMusicMode,
} from './screen.js';
import { musicModePress, RELEASE_GRACE_MS } from './intent.js';

// The screen's code is loaded on demand; a panel has it by the first tap
// (core/lazy.js prefetchParts), and so do these.
beforeAll(() => musicModeScreen.load());

const wait = (ms = 15) => new Promise((resolve) => setTimeout(resolve, ms));
const screens = () => [...document.querySelectorAll('.hd-detail--musicmode')];

let server;
let stop;
let ctx;

/** Until prepare has parked its screen (its chunks run between tasks). */
async function untilParked() {
  for (let i = 0; i < 40 && !musicModePrepared()?.parked; i += 1) await wait(5);
  expect(musicModePrepared()?.parked).toBe(true);
}

beforeEach(() => {
  _resetMusicMode();
  _resetLayers();
  _resetMusicModeScreen();
  document.body.replaceChildren();
  document.documentElement.className = '';
  delete document.documentElement.dataset.tier;
  server = createMockMusicServer({ latency: 1, images: false });
  stop = server.subscribe((state) => setMusicMode(state));
  ctx = { api: server.api };
});

afterEach(() => {
  closeMusicMode();
  closeAllDetails();
  _resetMusicModeScreen();
  _resetSurfaceManager();
  stop();
  vi.useRealTimers();
  delete document.documentElement.dataset.tier;
});

describe('prepare: built ahead, never seen, never reached', () => {
  beforeEach(async () => {
    server.seed({ rooms: ['kitchen', 'office'] });
    await wait();
  });

  it('parks the whole screen in the document, inert, in no stack', async () => {
    expect(prepareMusicMode(ctx)).toBe(true);
    await untilParked();
    const [root] = screens();
    expect(root).toBeTruthy();
    expect(root.classList.contains('is-parked')).toBe(true);
    expect(root.hasAttribute('inert')).toBe(true);
    // Built whole: the player, the transport, up next.
    expect(root.querySelector('.hd-mm__player')).toBeTruthy();
    expect(root.querySelector('.hd-mm__transport')).toBeTruthy();
    expect(root.querySelector('.hd-mm__queue')).toBeTruthy();
    // Not a screen yet: nothing about the board or the stack changed.
    expect(isDetailOpen()).toBe(false);
    expect(isMusicModeOpen()).toBe(false);
    expect(document.documentElement.classList.contains('hd-has-detail')).toBe(false);
    expect(layerOf(root).state).toBe('parked');
    expect(checkLayers()).toEqual([]);
  });

  it('a second prepare for the same screen is the same build', async () => {
    prepareMusicMode(ctx);
    prepareMusicMode(ctx);
    await untilParked();
    expect(screens()).toHaveLength(1);
  });

  it('becomes ready once its pictures and two frames are through', async () => {
    prepareMusicMode(ctx);
    for (let i = 0; i < 60 && !musicModePrepared()?.ready; i += 1) await wait(10);
    expect(musicModePrepared()).toMatchObject({ built: true, parked: true, ready: true });
  });

  it('does nothing while music mode is open', () => {
    openMusicMode(ctx);
    expect(prepareMusicMode(ctx)).toBe(false);
    expect(screens()).toHaveLength(1);
  });

  it('the low tier builds it but never parks it on the glass', async () => {
    document.documentElement.dataset.tier = 'low';
    prepareMusicMode(ctx);
    for (let i = 0; i < 50 && !musicModePrepared()?.built; i += 1) await wait(10);
    await wait(30);
    expect(musicModePrepared()).toMatchObject({ built: true, parked: false });
    expect(screens()).toHaveLength(0);
    const open = commitMusicMode(ctx);
    expect(open.root.isConnected).toBe(true);
    expect(open.root.querySelector('.hd-mm__player')).toBeTruthy();
  });
});

describe('commit: the screen built ahead is the one shown', () => {
  beforeEach(async () => {
    server.seed({ rooms: ['kitchen', 'office'] });
    await wait();
  });

  it('shows the prepared root itself, through its layer, and lifts inert after', async () => {
    const manager = createSurfaceManager({ log: { error: () => {} } });
    _resetSurfaceManager(manager);
    prepareMusicMode(ctx);
    await untilParked();
    const [parked] = screens();
    const open = commitMusicMode(ctx);
    expect(open.root).toBe(parked);
    expect(screens()).toHaveLength(1);
    expect(parked.classList.contains('is-parked')).toBe(false);
    expect(['entering', 'shown']).toContain(layerOf(parked).state);
    expect(isDetailOpen()).toBe(true);
    expect(manager.front()).toBe('detail');
    expect(document.documentElement.classList.contains('hd-has-detail')).toBe(true);
    expect(musicModePrepared()).toBeNull();
    // Reachable a frame or two later, and the way out has the focus.
    for (let i = 0; i < 40 && parked.hasAttribute('inert'); i += 1) await wait(10);
    expect(parked.hasAttribute('inert')).toBe(false);
    for (let i = 0; i < 20 && document.activeElement === document.body; i += 1) await wait(10);
    expect(document.activeElement?.classList.contains('hd-detail__back')).toBe(true);
    await wait(600);
    expect(layerOf(parked).state).toBe('shown');
    expect(checkLayers()).toEqual([]);
  });

  it('a commit before prepare finished finishes it first: never a half-built screen', () => {
    prepareMusicMode(ctx);
    // No task has run: prepare has built nothing yet.
    expect(musicModePrepared()).toMatchObject({ built: false, parked: false });
    const open = commitMusicMode(ctx);
    expect(screens()).toHaveLength(1);
    expect(open.root.isConnected).toBe(true);
    expect(open.root.classList.contains('is-parked')).toBe(false);
    expect(open.root.hasAttribute('inert')).toBe(false);
    expect(open.root.querySelector('.hd-mm__player')).toBeTruthy();
    expect(open.root.querySelector('.hd-detail__back')).toBeTruthy();
    expect(checkLayers()).toEqual([]);
  });

  it('a prepared screen for other rooms is not the one shown, and does not stay', async () => {
    prepareMusicMode(ctx, { preferRooms: ['Office'] });
    await untilParked();
    const [other] = screens();
    const open = commitMusicMode(ctx, { preferRooms: ['Kitchen'] });
    expect(open.root).not.toBe(other);
    expect(other.isConnected).toBe(false);
    expect(screens()).toEqual([open.root]);
    expect(checkLayers()).toEqual([]);
  });

  it('without a press it opens as it always did (a key, voice, the remote, the server)', () => {
    const open = openMusicMode(ctx);
    expect(open.root.isConnected).toBe(true);
    expect(open.root.classList.contains('hd-detail--musicmode')).toBe(true);
    expect(document.activeElement?.classList.contains('hd-detail__back')).toBe(true);
    expect(openMusicMode(ctx)).toBe(open);
  });

  it('closes and opens again, from a press each time', async () => {
    for (let i = 0; i < 3; i += 1) {
      prepareMusicMode(ctx);
      await untilParked();
      const open = commitMusicMode(ctx);
      closeMusicMode();
      expect(open.root.isConnected).toBe(false);
      expect(isDetailOpen()).toBe(false);
    }
    expect(screens()).toHaveLength(0);
    await wait(500);
    expect(checkLayers()).toEqual([]);
  });
});

describe('cancel: nothing is left behind', () => {
  beforeEach(async () => {
    server.seed({ rooms: ['kitchen'] });
    await wait();
  });

  it('takes a parked screen out of the document and the layers at once', async () => {
    prepareMusicMode(ctx);
    await untilParked();
    const [root] = screens();
    cancelMusicMode();
    expect(root.isConnected).toBe(false);
    expect(screens()).toHaveLength(0);
    expect(musicModePrepared()).toBeNull();
    expect(layerOf(root).state).toBe('detached');
    expect(checkLayers()).toEqual([]);
    expect(document.documentElement.classList.contains('hd-has-detail')).toBe(false);
  });

  it('a cancel in the middle of the build stops it there', async () => {
    prepareMusicMode(ctx);
    cancelMusicMode();
    await wait(60);
    expect(screens()).toHaveLength(0);
    expect(musicModePrepared()).toBeNull();
  });

  it('keeps the build out of the document for a quick re-press, then lets it go', async () => {
    prepareMusicMode(ctx);
    await untilParked();
    const [first] = screens();
    cancelMusicMode();
    prepareMusicMode(ctx);
    await untilParked();
    expect(screens()).toEqual([first]);
    cancelMusicMode();
    // The tap after a scroll uses it too.
    const open = commitMusicMode(ctx);
    expect(open.root).toBe(first);
    closeMusicMode();
    vi.useFakeTimers();
    prepareMusicMode(ctx);
    await vi.advanceTimersByTimeAsync(100);
    const [second] = screens();
    expect(second).not.toBe(first);
    cancelMusicMode();
    await vi.advanceTimersByTimeAsync(KEEP_MS + 10);
    vi.useRealTimers();
    prepareMusicMode(ctx);
    await untilParked();
    expect(screens()[0]).not.toBe(second);
  });
});

describe('a way in, pressed (./intent.js with the real lifecycle)', () => {
  beforeEach(async () => {
    server.seed({ rooms: ['kitchen'] });
    await wait();
  });

  const ptr = (type, x = 10, y = 10) => Object.assign(new Event(type, { bubbles: true }), { pointerId: 1, isPrimary: true, button: 0, clientX: x, clientY: y });

  function wayIn() {
    const button = document.createElement('button');
    button.addEventListener('click', () => openMusicMode(ctx));
    document.body.append(button);
    musicModePress(button, () => [ctx, {}]);
    return button;
  }

  it('a quick press builds it without drawing it; a held one draws it ahead too', async () => {
    const button = wayIn();
    // Fake time for the window between PRESS_HOLD_MS (build) and RENDER_HOLD_MS
    // (draw ahead): with real timers a loaded CI host can overshoot 80 ms past
    // the draw-ahead point, or not have run the build yet.
    vi.useFakeTimers();
    button.dispatchEvent(ptr('pointerdown'));
    await vi.advanceTimersByTimeAsync(80);
    expect(musicModePrepared()).toMatchObject({ dom: true, parked: false });
    expect(screens()).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(200);
    vi.useRealTimers();
    await untilParked();
    expect(screens()).toHaveLength(1);
    button.dispatchEvent(ptr('pointerup'));
    button.click();
    expect(isMusicModeOpen()).toBe(true);
  });

  it('press, hold, lift, click: the screen shown is the one built on the press', async () => {
    const button = wayIn();
    button.dispatchEvent(ptr('pointerdown'));
    await wait(70);
    await untilParked();
    const [parked] = screens();
    button.dispatchEvent(ptr('pointerup'));
    button.dispatchEvent(ptr('pointerleave'));
    button.click();
    expect(isMusicModeOpen()).toBe(true);
    expect(screens()).toEqual([parked]);
  });

  it('press, hold, then a scroll: nothing is left', async () => {
    const button = wayIn();
    button.dispatchEvent(ptr('pointerdown'));
    await wait(70);
    await untilParked();
    button.dispatchEvent(ptr('pointermove', 10, 40));
    expect(screens()).toHaveLength(0);
    button.dispatchEvent(ptr('pointercancel'));
    expect(screens()).toHaveLength(0);
    expect(isDetailOpen()).toBe(false);
    expect(checkLayers()).toEqual([]);
  });

  it('press, hold, lift with no click after: let go after the grace', async () => {
    const button = wayIn();
    button.dispatchEvent(ptr('pointerdown'));
    await wait(70);
    await untilParked();
    button.dispatchEvent(ptr('pointerup'));
    expect(screens()).toHaveLength(1);
    await wait(RELEASE_GRACE_MS + 60);
    expect(screens()).toHaveLength(0);
    expect(isDetailOpen()).toBe(false);
  });
});

describe('before its code is in (core/lazy.js: a tap that beat the prefetch)', () => {
  it('says the press was heard, then opens once the screen is loaded', async () => {
    // A fresh module graph: this one has not loaded the screen yet.
    vi.resetModules();
    const fresh = await import('./screen.js');
    const origin = document.createElement('button');
    document.body.append(origin);
    const onOpen = vi.fn();
    try {
      expect(fresh.musicModeScreen.loaded).toBeNull();
      expect(fresh.openMusicMode(ctx, { origin, onOpen })).toBeNull();
      expect(origin.getAttribute('aria-busy')).toBe('true');
      expect(screens()).toHaveLength(0);
      await fresh.musicModeScreen.load();
      await wait(0);
      expect(fresh.isMusicModeOpen()).toBe(true);
      expect(screens()).toHaveLength(1);
      expect(onOpen).toHaveBeenCalledTimes(1);
      expect(origin.hasAttribute('aria-busy')).toBe(false);
    } finally {
      fresh.closeMusicMode();
      fresh._resetMusicModeScreen();
      (await import('../../detail/screen.js')).closeAllDetails();
    }
  });

  it('brings the screen\'s stylesheet with its code, not before (issue 201)', async () => {
    vi.resetModules();
    const fresh = await import('./screen.js');
    const { lazySheet } = await import('../../core/lazy.js');
    expect(lazySheet).not.toHaveBeenCalled();
    await fresh.musicModeScreen.load();
    expect(lazySheet).toHaveBeenCalledTimes(1);
    fresh._resetMusicModeScreen();
  });

  it('a close before it is in means it never opens', async () => {
    vi.resetModules();
    const fresh = await import('./screen.js');
    expect(fresh.openMusicMode(ctx)).toBeNull();
    fresh.closeMusicMode();
    await fresh.musicModeScreen.load();
    await wait(0);
    expect(fresh.isMusicModeOpen()).toBe(false);
    expect(screens()).toHaveLength(0);
    fresh._resetMusicModeScreen();
  });
});
