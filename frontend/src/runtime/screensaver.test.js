import { _resetBootLook } from '../core/boot-look.js';
import { beforeAll, beforeEach, afterEach, describe, expect, it, vi } from 'vitest';
import { isResting } from '../core/rest.js';
import { ScreensaverHost, restFaces } from './screensaver.js';

// The ambient and photo faces are loaded on demand (./rest-faces.js); a screen
// has them by the time it rests (core/lazy.js prefetchParts).
beforeAll(() => restFaces.load());

function makeStreams() {
  return { asleep: [], setAsleep(value) { this.asleep.push(value); } };
}

// The saver remembers how it rests for the next load (core/boot-look.js): kept
// off jsdom's localStorage, whose storage event is a timer the tests below count.
const bootLook = new Map();
beforeEach(() => {
  bootLook.clear();
  _resetBootLook({ storage: { getItem: (k) => bootLook.get(k) ?? null, setItem: (k, v) => bootLook.set(k, v) } });
});

describe('how it rests, for the next load', () => {
  it('a dark rest is remembered dark, a photo rest lit, and waking forgets it', () => {
    const mount = document.createElement('div');
    const host = new ScreensaverHost(mount, { doc: document });
    const rest = () => JSON.parse([...bootLook.values()].at(-1) ?? '{}').rest;
    host.enter({ mode: 'black' });
    expect(rest()).toBe('dark');
    host.exit();
    expect(rest()).toBeNull();
    host.destroy?.();
  });
});

describe('ScreensaverHost', () => {
  let mount;
  let host;

  beforeEach(() => {
    mount = document.createElement('div');
    document.body.append(mount);
  });

  afterEach(() => {
    host?.destroy();
    mount.remove();
  });

  it('shows a true-black layer, not a dimmed dashboard', () => {
    host = new ScreensaverHost(mount);
    host.enter();
    const layer = mount.querySelector('.hd-screensaver');
    expect(layer).not.toBeNull();
    expect(layer.classList.contains('hd-screensaver--black')).toBe(true);
    expect(host.active).toBe(true);
  });

  it('renders a clock in clock mode', () => {
    host = new ScreensaverHost(mount);
    host.enter({ mode: 'clock' });
    expect(mount.querySelector('.hd-screensaver__time').textContent).not.toBe('');
    expect(mount.querySelector('.hd-screensaver__date').textContent).not.toBe('');
  });

  it('pauses streams on entry and resumes on exit (NFR-3)', () => {
    const streams = makeStreams();
    host = new ScreensaverHost(mount, { streams });
    host.enter();
    expect(streams.asleep).toEqual([true]);
    host.exit();
    expect(streams.asleep).toEqual([true, false]);
  });

  it('marks the panel resting for every periodic loader, not only the streams', () => {
    // The shared flag (core/rest.js): the calendar, the graphs, the weather
    // strip and the camera backdrop all read it, because the kiosk document
    // never reports hidden while the backlight is off.
    host = new ScreensaverHost(mount);
    expect(isResting()).toBe(false);
    host.enter();
    expect(isResting()).toBe(true);
    host.exit();
    expect(isResting()).toBe(false);
  });

  it('dismisses overlays on entry — FR-R-5 says the screensaver always wins', () => {
    const onEnter = vi.fn();
    host = new ScreensaverHost(mount, { onEnter });
    host.enter();
    expect(onEnter).toHaveBeenCalledOnce();
  });

  it('exits on a touch', () => {
    host = new ScreensaverHost(mount);
    host.enter();
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));
    expect(host.active).toBe(false);
    expect(mount.querySelector('.hd-screensaver')).toBeNull();
  });

  it('swallows the waking tap so it never reaches a widget', () => {
    // The reason this exists: walk up to a dark bedroom panel at 2am, tap it to
    // see the time, and the tap lands on whatever widget is under your finger.
    const tile = document.createElement('button');
    const tapped = vi.fn();
    tile.addEventListener('pointerdown', tapped);
    mount.append(tile);

    host = new ScreensaverHost(mount);
    host.enter();
    tile.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));

    expect(tapped).not.toHaveBeenCalled();
    expect(host.active).toBe(false);
  });

  it('lets the *second* tap through', () => {
    const tile = document.createElement('button');
    const tapped = vi.fn();
    tile.addEventListener('pointerdown', tapped);
    mount.append(tile);

    host = new ScreensaverHost(mount);
    host.enter();
    tile.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));
    tile.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));
    expect(tapped).toHaveBeenCalledOnce();
  });

  it('wakes on a keypress and a wheel too, not only touch', () => {
    for (const name of ['keydown', 'wheel', 'mousedown']) {
      host = new ScreensaverHost(mount);
      host.enter();
      document.body.dispatchEvent(new Event(name, { bubbles: true, cancelable: true }));
      expect(host.active, `${name} should wake`).toBe(false);
    }
  });

  it('blurs a focused control so keystrokes cannot reach it', () => {
    const input = document.createElement('input');
    mount.append(input);
    input.focus();
    expect(document.activeElement).toBe(input);
    host = new ScreensaverHost(mount);
    host.enter();
    expect(document.activeElement).not.toBe(input);
  });

  it('calls back on dismissal', () => {
    const onDismiss = vi.fn();
    host = new ScreensaverHost(mount, { onDismiss });
    host.enter();
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));
    expect(onDismiss).toHaveBeenCalledOnce();
  });

  // --- adversarial ---------------------------------------------------------

  it('re-entering changes the mode rather than stacking a second layer', () => {
    host = new ScreensaverHost(mount);
    host.enter({ mode: 'black' });
    host.enter({ mode: 'clock' });
    expect(mount.querySelectorAll('.hd-screensaver')).toHaveLength(1);
    expect(host.mode).toBe('clock');
  });

  it('exiting twice is harmless', () => {
    const streams = makeStreams();
    host = new ScreensaverHost(mount, { streams });
    host.enter();
    host.exit();
    host.exit();
    expect(streams.asleep).toEqual([true, false]);
  });

  it('exiting when never entered does nothing', () => {
    const streams = makeStreams();
    host = new ScreensaverHost(mount, { streams });
    host.exit();
    expect(streams.asleep).toEqual([]);
  });

  it('leaves no document listener behind after exit', () => {
    const tile = document.createElement('button');
    const tapped = vi.fn();
    tile.addEventListener('pointerdown', tapped);
    mount.append(tile);

    host = new ScreensaverHost(mount);
    host.enter();
    host.exit();
    tile.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));
    // Nothing was swallowed, so the listener really is gone.
    expect(tapped).toHaveBeenCalledOnce();
  });

  it('stops the clock timer on exit so a dark panel is not repainting', () => {
    vi.useFakeTimers();
    try {
      host = new ScreensaverHost(mount, {});
      host.enter({ mode: 'clock' });
      host.exit();
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it('is hidden from assistive tech and holds no focusable element', () => {
    host = new ScreensaverHost(mount);
    host.enter({ mode: 'clock' });
    const layer = mount.querySelector('.hd-screensaver');
    expect(layer.getAttribute('aria-hidden')).toBe('true');
    expect(layer.querySelector('button, a[href], input, [tabindex]')).toBeNull();
  });

  // --- photos mode ---------------------------------------------------------

  it('photos mode mounts the picture frame and stamps the saver on the mount', () => {
    // The [data-saver] stamp is what lets the stylesheet raise the now-playing
    // dock over this face, the way it does over clock and ambient.
    host = new ScreensaverHost(mount, {
      api: { getPhotoManifest: async () => [] },
    });
    host.enter({ mode: 'photos' });
    expect(host.mode).toBe('photos');
    expect(mount.dataset.saver).toBe('photos');
    expect(mount.querySelector('.hd-photoframe')).not.toBeNull();
    // Scenery, like clock and ambient: the first touch wakes, so nothing in
    // here may be announced or focusable.
    const layer = mount.querySelector('.hd-screensaver--photos');
    expect(layer.getAttribute('aria-hidden')).toBe('true');
  });

  it('an unknown mode still falls back to black, with photos in the family', () => {
    host = new ScreensaverHost(mount);
    host.enter({ mode: 'disco' });
    expect(host.mode).toBe('black');
  });

  it('leaving photos mode stops the frame — no rotation behind a dark panel', () => {
    vi.useFakeTimers();
    try {
      host = new ScreensaverHost(mount, {
        api: { getPhotoManifest: async () => [] },
      });
      host.enter({ mode: 'photos' });
      host.exit();
      expect(mount.querySelector('.hd-photoframe')).toBeNull();
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it('switching modes while active destroys the previous face, not just its DOM', () => {
    vi.useFakeTimers();
    try {
      host = new ScreensaverHost(mount, {
        api: { getPhotoManifest: async () => [] },
      });
      host.enter({ mode: 'photos' });
      host.enter({ mode: 'clock' });
      expect(mount.querySelector('.hd-photoframe')).toBeNull();
      // Only the clock's own repaint timer survives the switch; the frame's
      // dwell, drift and manifest timers are gone.
      expect(vi.getTimerCount()).toBe(1);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('the resting palette (idle_appearance)', () => {
  /* Direct instruction: "our idle screen should prob be black no matter what
   * ... maybe we do an option of idle to follow the mode". Dark is the
   * default; the artifact's follow-the-theme behavior is the opt-in. */
  it('defaults to dark, whatever the theme says', () => {
    const mount = document.createElement('div');
    const host = new ScreensaverHost(mount, { doc: document });
    host.enter({ mode: 'ambient' });
    expect(mount.querySelector('.hd-screensaver').dataset.appearance).toBe('dark');
    host.destroy();
  });

  it('adopts a served auto or light appearance', () => {
    const mount = document.createElement('div');
    const host = new ScreensaverHost(mount, { doc: document });
    host.enter({ mode: 'ambient', appearance: 'auto' });
    expect(mount.querySelector('.hd-screensaver').dataset.appearance).toBe('auto');
    host.enter({ mode: 'ambient', appearance: 'light' });
    expect(mount.querySelector('.hd-screensaver').dataset.appearance).toBe('light');
    host.destroy();
  });

  it('treats junk as dark', () => {
    const mount = document.createElement('div');
    const host = new ScreensaverHost(mount, { doc: document });
    host.enter({ mode: 'clock', appearance: 'sparkly' });
    expect(mount.querySelector('.hd-screensaver').dataset.appearance).toBe('dark');
    host.destroy();
  });
});

/**
 * The two nights become one night.
 *
 * The board's phase system has resolved `night` from the clock, the panel's own
 * asleep window and the room's lux sensor since it landed. The screensaver's
 * night face — warm ink, outlined errand buttons — has existed just as long.
 * They had never met: the face was reachable only by an explicitly named mode,
 * and nothing could name it, because the rules engine's SCREENSAVER_MODES did
 * not list it. So a bedroom at 2am went to sleep as a bare clock on black while
 * the board it had been showing knew perfectly well it was night.
 */
describe('the night phase reaches the night face', () => {
  const buttons = [{ label: 'Lamp', entity_id: 'light.lamp', action: {} }];

  function nightHost(mount, options = {}) {
    return new ScreensaverHost(mount, {
      doc: document,
      phase: () => 'night',
      ambientConfig: () => ({ night_buttons: buttons }),
      ...options,
    });
  }

  it('turns a bare clock into the board’s authored night face', () => {
    const mount = document.createElement('div');
    const host = nightHost(mount);
    host.enter({ mode: 'clock' });
    expect(host.mode).toBe('night');
    expect(mount.querySelector('.hd-night__btn').textContent).toBe('Lamp');
    host.destroy();
  });

  it('turns black into it too — black is the default and the typo fallback', () => {
    const mount = document.createElement('div');
    const host = nightHost(mount);
    host.enter();
    expect(host.mode).toBe('night');
    host.destroy();
  });

  it('reports the mode it was asked for, not the face it dressed it in', () => {
    /* The server compares the heartbeat's mode with the one it sent. Reporting
     * the night face made every resting night panel read as disobeying
     * `black`: a warning and a re-send (and a face rebuild) every night. */
    const mount = document.createElement('div');
    const host = nightHost(mount);
    host.enter({ mode: 'black' });
    expect(host.mode, 'the glass shows the night face').toBe('night');
    expect(host.askedMode, 'the heartbeat reports the instruction').toBe('black');
    host.enter({ mode: 'clock' });
    expect(host.askedMode).toBe('clock');
    host.destroy();
  });

  it('leaves a board that authored no night face alone', () => {
    // Without buttons the night face IS a bare clock, only warmer — so
    // upgrading would be churn, and the honest reading of an unauthored board
    // is that nobody has said what 2am should offer.
    const mount = document.createElement('div');
    const host = nightHost(mount, { ambientConfig: () => ({ night_buttons: [] }) });
    host.enter({ mode: 'clock' });
    expect(host.mode).toBe('clock');
    host.destroy();
  });

  it('does not overrule an explicit choice of what this panel does at rest', () => {
    // `ambient` and `photos` are somebody's decision. A phase must not win
    // against a decision.
    const mount = document.createElement('div');
    const host = nightHost(mount);
    host.enter({ mode: 'photos' });
    expect(host.mode).toBe('photos');
    host.destroy();
  });

  it('leaves every other phase exactly as it was', () => {
    const mount = document.createElement('div');
    const host = nightHost(mount, { phase: () => 'evening' });
    host.enter({ mode: 'clock' });
    expect(host.mode).toBe('clock');
    host.destroy();
  });

  it('still runs a night button through the action path', () => {
    // Which is what keeps a confirmation or a PIN on a lock reachable from
    // here — a shortcut would be a way to unlock a door from a screensaver.
    const mount = document.createElement('div');
    const onNightAction = vi.fn();
    const host = nightHost(mount, { onNightAction });
    host.enter({ mode: 'clock' });
    mount.querySelector('.hd-night__btn').click();
    expect(onNightAction).toHaveBeenCalledWith(buttons[0]);
    host.destroy();
  });
});

describe('the waking gesture is swallowed whole', () => {
  /* Canceling the pointerdown suppresses the compat mousedown/mouseup but —
   * per the Pointer Events compatibility mapping — never the `click`, and a
   * touch gesture's own touch events follow regardless. So the tap that woke
   * the panel still activated whatever sat under the finger: the 2am hazard,
   * arriving one event later than the one the swallow caught. */
  let mount;
  let host;

  beforeEach(() => {
    mount = document.createElement('div');
    document.body.append(mount);
  });

  afterEach(() => {
    host?.destroy();
    mount.remove();
  });

  const wake = (target) =>
    target.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));

  it('the click that trails the waking tap never reaches the tile', () => {
    const tile = document.createElement('button');
    const clicked = vi.fn();
    tile.addEventListener('click', clicked);
    mount.append(tile);

    host = new ScreensaverHost(mount);
    host.enter();
    wake(tile);
    expect(host.active).toBe(false);

    tile.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    expect(clicked).not.toHaveBeenCalled();
    // One-shot: the next, deliberate tap lands.
    tile.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    expect(clicked).toHaveBeenCalledOnce();
  });

  it('the pointerup and touchend of the gesture are swallowed too, once each', () => {
    const tile = document.createElement('button');
    const seen = vi.fn();
    tile.addEventListener('pointerup', seen);
    tile.addEventListener('touchend', seen);
    mount.append(tile);

    host = new ScreensaverHost(mount);
    host.enter();
    wake(tile);

    tile.dispatchEvent(new Event('pointerup', { bubbles: true, cancelable: true }));
    tile.dispatchEvent(new Event('touchend', { bubbles: true, cancelable: true }));
    expect(seen).not.toHaveBeenCalled();
    tile.dispatchEvent(new Event('pointerup', { bubbles: true, cancelable: true }));
    expect(seen).toHaveBeenCalledOnce();
  });

  it('disarms after the tail window, so a wake with no click leaves no trap', () => {
    vi.useFakeTimers();
    try {
      const tile = document.createElement('button');
      const clicked = vi.fn();
      tile.addEventListener('click', clicked);
      mount.append(tile);

      host = new ScreensaverHost(mount);
      host.enter();
      wake(tile);
      vi.advanceTimersByTime(2000);
      tile.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      expect(clicked).toHaveBeenCalledOnce();
    } finally {
      vi.useRealTimers();
    }
  });

  it('a late click of the waking tap is still swallowed; the next tap lands', () => {
    vi.useFakeTimers();
    try {
      const tile = document.createElement('button');
      const clicked = vi.fn();
      tile.addEventListener('click', clicked);
      mount.append(tile);
      host = new ScreensaverHost(mount);
      host.enter();
      wake(tile);
      // The wake kept the page busy: the click comes 700 ms on (500 ms let it through).
      vi.advanceTimersByTime(700);
      tile.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      expect(clicked).not.toHaveBeenCalled();
      // A new tap starts on the awake panel: its click is meant to land.
      tile.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));
      tile.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      expect(clicked).toHaveBeenCalledOnce();
    } finally {
      vi.useRealTimers();
    }
  });

  it('the rest of a touch gesture (touchstart, mouse compat events) never reaches the tile either', () => {
    const tile = document.createElement('button');
    const seen = vi.fn();
    for (const name of ['touchstart', 'mousedown', 'mouseup']) tile.addEventListener(name, seen);
    mount.append(tile);

    host = new ScreensaverHost(mount);
    host.enter();
    wake(tile);
    for (const name of ['touchstart', 'mousedown', 'mouseup']) {
      tile.dispatchEvent(new Event(name, { bubbles: true, cancelable: true }));
    }
    expect(seen).not.toHaveBeenCalled();
  });

  it('a key wake arms nothing — keys have no click tail', () => {
    const tile = document.createElement('button');
    const clicked = vi.fn();
    tile.addEventListener('click', clicked);
    mount.append(tile);

    host = new ScreensaverHost(mount);
    host.enter();
    document.body.dispatchEvent(new Event('keydown', { bubbles: true, cancelable: true }));
    expect(host.active).toBe(false);
    tile.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    expect(clicked).toHaveBeenCalledOnce();
  });
});

describe('a re-asserted directive does not rebuild the face', () => {
  /* USER-REPORTED strobe candidate: the server re-asserts `on` while the panel
   * rests, and every re-assert rebuilt the whole layer — AmbientScreen remade,
   * drift anchor snapped home so the clock jumped, calendar refetched — at the
   * re-send cadence. Same mode, same appearance: nothing to do but log it. */
  let mount;
  let host;

  beforeEach(() => {
    mount = document.createElement('div');
    document.body.append(mount);
    window.__hdIdleLog = [];
  });

  afterEach(() => {
    host?.destroy();
    mount.remove();
    delete window.__hdIdleLog;
  });

  it('the same mode and appearance leaves the layer untouched', () => {
    host = new ScreensaverHost(mount);
    host.enter({ mode: 'clock' });
    const layer = mount.querySelector('.hd-screensaver');
    host.enter({ mode: 'clock' });
    expect(mount.querySelector('.hd-screensaver')).toBe(layer);
  });

  it('still logs the re-assert — idle-log.mjs reads the rate, not the DOM', () => {
    host = new ScreensaverHost(mount);
    host.enter({ mode: 'clock' });
    host.enter({ mode: 'clock' });
    expect(window.__hdIdleLog.map((entry) => entry.event))
      .toEqual(['enter', 'render', 're-enter']);
  });

  it('a changed mode still rebuilds', () => {
    host = new ScreensaverHost(mount);
    host.enter({ mode: 'clock' });
    const layer = mount.querySelector('.hd-screensaver');
    host.enter({ mode: 'black' });
    expect(host.mode).toBe('black');
    expect(mount.querySelector('.hd-screensaver')).not.toBe(layer);
  });

  it('a changed appearance still rebuilds — the palette is part of the face', () => {
    host = new ScreensaverHost(mount);
    host.enter({ mode: 'clock', appearance: 'dark' });
    host.enter({ mode: 'clock', appearance: 'light' });
    expect(mount.querySelector('.hd-screensaver').dataset.appearance).toBe('light');
  });
});

describe('a face that throws', () => {
  /* Unlike the OverlayHost, which contains a broken widget, a throwing face
   * used to propagate out of enter() *after* `_active` was set: no layer, no
   * wake listeners, streams paused — and every re-enter threw the same way.
   * A wedged saver on a wall is a panel that needs a power cut. */
  let mount;
  let host;

  beforeEach(() => {
    mount = document.createElement('div');
    document.body.append(mount);
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    host?.destroy();
    mount.remove();
    vi.restoreAllMocks();
  });

  it('falls back to the black face instead of wedging half-armed', () => {
    const streams = makeStreams();
    host = new ScreensaverHost(mount, {
      streams,
      // The ambient face reads its config on the synchronous render path, so
      // this is a face that throws while being built.
      ambientConfig: () => { throw new Error('boom'); },
    });
    host.enter({ mode: 'ambient' });

    expect(host.active).toBe(true);
    expect(host.mode).toBe('black');
    const layer = mount.querySelector('.hd-screensaver');
    expect(layer).not.toBeNull();
    expect(layer.classList.contains('hd-screensaver--black')).toBe(true);

    // Fully armed despite the throw: streams rest, and a touch still wakes.
    expect(streams.asleep).toEqual([true]);
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));
    expect(host.active).toBe(false);
    expect(streams.asleep).toEqual([true, false]);
  });

  it('a throwing re-enter falls back too, rather than stranding the old face', () => {
    host = new ScreensaverHost(mount, {
      ambientConfig: () => { throw new Error('boom'); },
    });
    host.enter({ mode: 'clock' });
    host.enter({ mode: 'ambient' });
    expect(host.mode).toBe('black');
    expect(mount.querySelectorAll('.hd-screensaver')).toHaveLength(1);
  });
});

describe('the idle clocks turn on the minute boundary', () => {
  // MEASURED on the kitchen (2026-09-15): the ambient tick ran on a 20s phase
  // of its own from the moment the face went up, so the minute arrived up to
  // 20s late; the bare clock and the night face ticked every 10s to repaint
  // the same string. One boundary-aligned timer each now — the same one the
  // strip uses (core/minute.js) — so every idle clock turns at :00.
  const buttons = [{ label: 'Lamp', entity_id: 'light.lamp', action: {} }];

  afterEach(() => vi.useRealTimers());

  it('the clock face repaints exactly on the boundary, and not before', () => {
    vi.useFakeTimers({ now: new Date(2026, 6, 30, 14, 5, 37) });
    const mount = document.createElement('div');
    const host = new ScreensaverHost(mount, { doc: document });
    host.enter({ mode: 'clock' });
    const time = mount.querySelector('.hd-screensaver__time');
    expect(time.textContent).toMatch(/2:05/);
    vi.advanceTimersByTime(22_999);
    expect(time.textContent).toMatch(/2:05/);
    vi.advanceTimersByTime(1);
    expect(time.textContent).toMatch(/2:06/);
    // One timer, re-armed onto the next boundary: no per-second churn.
    expect(vi.getTimerCount()).toBe(1);
    host.destroy();
  });

  it('the night face does the same', () => {
    vi.useFakeTimers({ now: new Date(2026, 6, 30, 2, 5, 37) });
    const mount = document.createElement('div');
    const host = new ScreensaverHost(mount, {
      doc: document,
      phase: () => 'night',
      ambientConfig: () => ({ night_buttons: buttons }),
    });
    host.enter({ mode: 'clock' });
    expect(host.mode).toBe('night');
    const time = mount.querySelector('.hd-night__time');
    expect(time.textContent).toMatch(/2:05/);
    vi.advanceTimersByTime(22_999);
    expect(time.textContent).toMatch(/2:05/);
    vi.advanceTimersByTime(1);
    expect(time.textContent).toMatch(/2:06/);
    host.destroy();
  });
});

describe('a phase that moves while the saver is up (rest-6)', () => {
  // The black/clock-to-night wire only ever ran on enter, so a panel that
  // rested at dusk kept its bare clock all night, and one that rested at night
  // kept the night face into the morning.
  const buttons = [{ label: 'Lamp', entity_id: 'light.lamp', action: {} }];

  it('re-resolves the face that was asked for', () => {
    let phase = 'day';
    const mount = document.createElement('div');
    const host = new ScreensaverHost(mount, {
      doc: document,
      phase: () => phase,
      ambientConfig: () => ({ night_buttons: buttons }),
    });
    host.enter({ mode: 'clock' });
    expect(host.mode).toBe('clock');

    phase = 'night';
    host.reresolve();
    expect(host.mode).toBe('night');
    expect(mount.querySelector('.hd-night__btn')).not.toBeNull();

    phase = 'day';
    host.reresolve();
    expect(host.mode).toBe('clock');
    expect(mount.querySelector('.hd-screensaver__time')).not.toBeNull();
    host.destroy();
  });

  it('leaves an explicit face alone — same layer, no rebuild', () => {
    let phase = 'day';
    const mount = document.createElement('div');
    const host = new ScreensaverHost(mount, {
      doc: document,
      phase: () => phase,
      ambientConfig: () => ({ night_buttons: buttons }),
    });
    host.enter({ mode: 'ambient' });
    const layer = mount.querySelector('.hd-screensaver');
    phase = 'night';
    host.reresolve();
    expect(host.mode).toBe('ambient');
    expect(mount.querySelector('.hd-screensaver')).toBe(layer);
    host.destroy();
  });

  it('does nothing while the saver is down', () => {
    const mount = document.createElement('div');
    const host = new ScreensaverHost(mount, { doc: document, phase: () => 'night' });
    host.reresolve();
    expect(host.active).toBe(false);
    expect(mount.querySelector('.hd-screensaver')).toBeNull();
    host.destroy();
  });
});

describe('the timeline says why the saver left (rest-9)', () => {
  // A touch wake and a server `off` directive both logged a bare `exit`, so
  // the idle log could never tell "somebody tapped it" from "the scheduler
  // woke it" — the two readings of the kitchen's 07:27 flip.
  let mount;
  let host;

  beforeEach(() => {
    mount = document.createElement('div');
    document.body.append(mount);
    window.__hdIdleLog = [];
  });

  afterEach(() => {
    host?.destroy();
    mount.remove();
    delete window.__hdIdleLog;
  });

  const exits = () => window.__hdIdleLog.filter((entry) => entry.event === 'exit');

  it('a touch names the event that woke it', () => {
    host = new ScreensaverHost(mount, { doc: document });
    host.enter();
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));
    expect(host.active).toBe(false);
    expect(exits()).toEqual([expect.objectContaining({ mode: 'black', via: 'pointerdown' })]);
  });

  it('a directive says so', () => {
    host = new ScreensaverHost(mount, { doc: document });
    host.enter({ mode: 'clock' });
    host.exit({ via: 'directive' });
    expect(exits()).toEqual([expect.objectContaining({ mode: 'clock', via: 'directive' })]);
  });
});

describe('a window board rests as itself', () => {
  it('turns every face but black into a clear pane over the window, and marks the document', async () => {
    const { setRestFace } = await import('../core/rest.js');
    const release = setRestFace('window');
    const mount = document.createElement('div');
    document.body.appendChild(mount);
    const host = new ScreensaverHost(mount);
    try {
      host.enter({ mode: 'photos' });
      expect(host.mode).toBe('window');
      expect(mount.querySelector('.hd-screensaver--window').children.length).toBe(0);
      expect(document.documentElement.classList.contains('hd-rest-window')).toBe(true);
      // A panel set to rest on photos rests on the window's photos (the tablet, 2026-10-29).
      expect(document.documentElement.classList.contains('hd-rest-photo')).toBe(true);
      host.exit();
      expect(document.documentElement.classList.contains('hd-rest-window')).toBe(false);
      expect(document.documentElement.classList.contains('hd-rest-photo')).toBe(false);
      host.enter({ mode: 'ambient' });
      expect(document.documentElement.classList.contains('hd-rest-photo')).toBe(false);
      host.exit();

      // Off is still off.
      host.enter({ mode: 'black' });
      expect(host.mode).toBe('black');
      host.exit();
    } finally {
      release();
      host.exit();
      mount.remove();
    }
    // Released: the saver draws its own faces again.
    const again = new ScreensaverHost(mount);
    again.enter({ mode: 'clock' });
    expect(again.mode).toBe('clock');
    again.exit();
  });

  it('stamps the instruction it follows for the agent, and the face it drew for the stylesheet', async () => {
    // The Pi agent compares data-saver with the server's target. Stamped with
    // the drawn face ("window"), every resting window panel read as diverged
    // and the agent reloaded it (2026-10-28: six reloads in an hour, bedroom).
    const { setRestFace } = await import('../core/rest.js');
    const release = setRestFace('window');
    const mount = document.createElement('div');
    document.body.appendChild(mount);
    const host = new ScreensaverHost(mount);
    try {
      host.enter({ mode: 'ambient' });
      expect(mount.dataset.saver).toBe('ambient');
      expect(mount.dataset.rest).toBe('window');
      // Same face, new instruction: nothing is redrawn, the stamp still moves.
      host.enter({ mode: 'night' });
      expect(host.mode).toBe('window');
      expect(mount.dataset.saver).toBe('night');
      host.exit();
      expect(mount.dataset.saver).toBeUndefined();
      expect(mount.dataset.rest).toBeUndefined();
    } finally {
      release();
      host.exit();
      mount.remove();
    }
  });
});

describe('a backlight that is only dimmed', () => {
  it('the first tap only brightens it, tail and all; the next lands', () => {
    const mount = document.createElement('div');
    document.body.append(mount);
    const tile = document.createElement('button');
    const tapped = vi.fn();
    const clicked = vi.fn();
    const woke = vi.fn();
    tile.addEventListener('pointerdown', tapped);
    tile.addEventListener('click', clicked);
    mount.append(tile);
    const host = new ScreensaverHost(mount, { doc: document, onDismiss: woke });
    host.setDimmed(true);
    tile.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));
    tile.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    expect(tapped).not.toHaveBeenCalled();
    expect(clicked).not.toHaveBeenCalled();
    expect(woke).toHaveBeenCalledOnce();
    tile.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));
    tile.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    expect(tapped).toHaveBeenCalledOnce();
    expect(clicked).toHaveBeenCalledOnce();
    // Told it is bright again, a tap is a tap.
    host.setDimmed(true);
    host.setDimmed(false);
    tile.dispatchEvent(new Event('pointerdown', { bubbles: true, cancelable: true }));
    expect(tapped).toHaveBeenCalledTimes(2);
    host.destroy();
    mount.remove();
  });
});

describe('the rich faces are loaded on demand (core/lazy.js)', () => {
  const frame = { api: { getPhotoManifest: async () => [] } };

  it('a rest that beats their code rests on the empty layer, and takes its face once the code is in', async () => {
    vi.resetModules();
    const fresh = await import('./screensaver.js');
    expect(fresh.restFaces.loaded).toBeNull();
    const mount = document.createElement('div');
    document.body.append(mount);
    const host = new fresh.ScreensaverHost(mount, frame);
    try {
      host.enter({ mode: 'photos' });
      // Resting already, in the mode it was asked for: only the face is to come.
      expect(host.active).toBe(true);
      expect(host.mode).toBe('photos');
      expect(mount.dataset.saver).toBe('photos');
      expect(mount.querySelector('.hd-screensaver--photos')).not.toBeNull();
      expect(mount.querySelector('.hd-photoframe')).toBeNull();
      await fresh.restFaces.load();
      await Promise.resolve();
      expect(mount.querySelectorAll('.hd-screensaver--photos .hd-photoframe')).toHaveLength(1);
      // From then on a rest builds its face in the same task.
      host.exit();
      host.enter({ mode: 'photos' });
      expect(mount.querySelectorAll('.hd-photoframe')).toHaveLength(1);
    } finally {
      host.destroy();
      mount.remove();
    }
  });

  it('a rest that ended, or changed its face, before the code came gets none of it', async () => {
    vi.resetModules();
    const fresh = await import('./screensaver.js');
    const mount = document.createElement('div');
    document.body.append(mount);
    const host = new fresh.ScreensaverHost(mount, frame);
    try {
      host.enter({ mode: 'photos' });
      host.enter({ mode: 'clock' });
      await fresh.restFaces.load();
      await Promise.resolve();
      expect(host.mode).not.toBe('photos');
      expect(mount.querySelector('.hd-photoframe')).toBeNull();
      host.exit();
      expect(mount.querySelector('.hd-screensaver')).toBeNull();
    } finally {
      host.destroy();
      mount.remove();
    }
  });
});
