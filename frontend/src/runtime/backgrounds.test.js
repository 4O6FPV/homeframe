/**
 * Dashboard backgrounds — FR-B-7.
 *
 * "Each background type renders on device; night variant applies on schedule."
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setResting } from '../core/rest.js';
import { closeAllDetails, openDetail } from '../detail/screen.js';
import { ALBUM_ROTATE_MS, albumRotateMs, BackgroundHost, cssColour, cssGradient, defaultIsNight, nightDecider, photoSize, photoUrl } from './backgrounds.js';

let target;
let host;

/** Detached images the camera background preloads into, in creation order. */
let preloaded;
let RealImage;

function installImageStub({ decode = () => Promise.resolve() } = {}) {
  preloaded = [];
  class StubImage {
    constructor() {
      this.decoding = 'sync';
      this._src = '';
      preloaded.push(this);
    }

    set src(value) {
      this._src = value;
    }

    get src() {
      return this._src;
    }

    decode() {
      return decode(this);
    }
  }
  globalThis.Image = StubImage;
}

beforeEach(() => {
  RealImage = globalThis.Image;
  vi.useFakeTimers();
  target = document.createElement('div');
  document.body.appendChild(target);
});

afterEach(() => {
  host?.destroy();
  target.remove();
  closeAllDetails();
  globalThis.Image = RealImage;
  setResting(false);
  vi.useRealTimers();
});

const make = (options = {}) => {
  host = new BackgroundHost(target, options);
  return host;
};

describe('background kinds', () => {
  it('applies a solid colour', () => {
    make().apply({ kind: 'solid', value: '#101418', blur: 0, dim: 0 });
    expect(target.style.background).toBeTruthy();
  });

  it('applies a gradient', () => {
    make().apply({
      kind: 'gradient',
      value: 'linear-gradient(180deg, #101418, #1f2732)',
      blur: 0,
      dim: 0,
    });
    expect(target.style.background).toContain('gradient');
  });

  it('applies an image layer beneath the widgets', () => {
    make().apply({ kind: 'image', value: '/local/kitchen.jpg', blur: 0, dim: 0 });
    const layer = target.querySelector('.hd-background--image');
    expect(layer).not.toBeNull();
    expect(layer.style.backgroundImage).toContain('kitchen.jpg');
  });

  it('applies blur and dim', () => {
    make().apply({ kind: 'image', value: '/local/kitchen.jpg', blur: 50, dim: 40 });
    const layer = target.querySelector('.hd-background');
    expect(layer.style.filter).toContain('blur');
    expect(layer.classList.contains('is-dimmed')).toBe(true);
    expect(layer.style.getPropertyValue('--hd-bg-dim')).toBe('0.4');
  });

  it('renders a camera background as snapshots, not a live decode', async () => {
    // A background that opened a live stream would make the NFR-3 concurrent
    // cap a lie.
    installImageStub();
    const frigate = { snapshotUrl: (camera) => `/api/frigate/snapshot/${camera}` };
    make({ frigate }).apply({ kind: 'camera', value: 'camera.frontdoor', blur: 0, dim: 0 });
    await Promise.resolve();
    await Promise.resolve();

    const layer = target.querySelector('.hd-background--camera');
    expect(layer.getAttribute('src')).toContain('/api/frigate/snapshot/frontdoor');
  });

  it('a camera background without Frigate configured renders nothing', () => {
    make().apply({ kind: 'camera', value: 'camera.frontdoor', blur: 0, dim: 0 });
    expect(target.querySelector('.hd-background')).toBeNull();
  });
});

describe('the camera background was the last full-screen blinker (v2)', () => {
  /**
   * It swapped a live full-viewport img.src every fifteen seconds with a
   * Date.now() buster and no predecode — the exact mechanism camera.js
   * documents and fixed for tiles ("reads as the whole wall of cameras
   * blinking") — and it never stood down: it kept fetching and decoding under
   * open sheets and under the screensaver. Hidden is not stopped.
   */
  const frigate = { snapshotUrl: (camera) => `/api/frigate/snapshot/${camera}` };
  const flush = async () => {
    await Promise.resolve();
    await Promise.resolve();
  };
  const cameraBackground = { kind: 'camera', value: 'frontdoor', blur: 0, dim: 0 };

  it('decodes the next frame off-screen before swapping it in', async () => {
    let release;
    installImageStub({ decode: () => new Promise((resolve) => { release = resolve; }) });
    make({ frigate }).apply(cameraBackground);
    const layer = target.querySelector('.hd-background--camera');

    // The fetch went to a detached image; the full-viewport element still
    // shows whatever it was showing.
    expect(preloaded).toHaveLength(1);
    expect(layer.getAttribute('src')).toBeNull();

    release();
    await flush();
    expect(layer.getAttribute('src')).toBe(preloaded[0].src);
  });

  it('asks for one stable URL — the buster lives in the backend now', async () => {
    // A unique URL per refresh meant the browser could never reuse a decoded
    // frame. FrigateClient.snapshot busts the UPSTREAM request, which is where
    // the buster was actually needed.
    installImageStub();
    make({ frigate }).apply(cameraBackground);
    await flush();
    await vi.advanceTimersByTimeAsync(15_000);

    expect(preloaded.length).toBeGreaterThan(1);
    expect(preloaded[0].src).toBe(preloaded[1].src);
    expect(preloaded[0].src).not.toMatch(/[?&]t=/);
  });

  it('keeps the frame it has when a refresh fails to decode', async () => {
    installImageStub();
    make({ frigate }).apply(cameraBackground);
    await flush();
    const layer = target.querySelector('.hd-background--camera');
    const shown = layer.getAttribute('src');

    installImageStub({ decode: () => Promise.reject(new Error('network')) });
    await vi.advanceTimersByTimeAsync(15_000);
    expect(layer.getAttribute('src')).toBe(shown);
  });

  it('stands down while the panel sleeps, and resumes on wake', async () => {
    // The screensaver tells the stream manager the panel is asleep; the
    // background listens to the same answer rather than keeping a full-screen
    // fetch-and-decode running into a switched-off backlight.
    installImageStub();
    const streams = { asleep: true };
    make({ frigate, streams }).apply(cameraBackground);
    await vi.advanceTimersByTimeAsync(45_000);
    expect(preloaded).toHaveLength(0);

    streams.asleep = false;
    await vi.advanceTimersByTimeAsync(15_000);
    expect(preloaded.length).toBeGreaterThan(0);
  });

  it('rests with the shared flag, and a wake repays the skipped tick at once', async () => {
    // The saver's own word (core/rest.js), not only the stream manager's —
    // and unlike the plain skip, waking does not wait out the remainder of
    // the 15s slot: the wall behind the board is current before the eye is.
    installImageStub();
    make({ frigate }).apply(cameraBackground);
    await flush();
    const before = preloaded.length;

    setResting(true);
    await vi.advanceTimersByTimeAsync(45_000);
    expect(preloaded.length).toBe(before);

    setResting(false);
    await flush();
    expect(preloaded.length).toBeGreaterThan(before);
  });

  it('stands down under an open detail sheet', async () => {
    installImageStub();
    make({ frigate }).apply(cameraBackground);
    await flush();
    const before = preloaded.length;

    openDetail({ title: 'Kitchen Lights', body: document.createElement('div') });
    await vi.advanceTimersByTimeAsync(30_000);
    expect(preloaded.length).toBe(before);

    closeAllDetails();
    await vi.advanceTimersByTimeAsync(15_000);
    expect(preloaded.length).toBeGreaterThan(before);
  });

  it('a torn-down background does not paint from a decode still in flight', async () => {
    let release;
    installImageStub({ decode: () => new Promise((resolve) => { release = resolve; }) });
    make({ frigate }).apply(cameraBackground);
    const layer = target.querySelector('.hd-background--camera');

    host.apply(null);
    release();
    await flush();
    expect(layer.getAttribute('src')).toBeNull();
  });
});

describe('night variant', () => {
  const day = { kind: 'solid', value: '#ffffff', blur: 0, dim: 0 };
  const night = { kind: 'solid', value: '#000000', blur: 0, dim: 60 };

  it('uses the day background during the day', () => {
    make({ isNight: () => false }).apply({ ...day, night_variant: night });
    expect(host.activeBackground().value).toBe('#ffffff');
  });

  it('uses the night variant at night', () => {
    make({ isNight: () => true }).apply({ ...day, night_variant: night });
    expect(host.activeBackground().value).toBe('#000000');
  });

  it('switches without a reload when the clock crosses over', () => {
    // A panel on since morning must still dim at night; §7 warns against
    // panels that stay bright at 3am.
    let night_now = false;
    make({ isNight: () => night_now }).apply({ ...day, night_variant: night });
    expect(host.activeBackground().value).toBe('#ffffff');

    night_now = true;
    vi.advanceTimersByTime(60_000);
    expect(host.activeBackground().value).toBe('#000000');
  });

  it('falls back to the single background when no variant is set', () => {
    make({ isNight: () => true }).apply(day);
    expect(host.activeBackground().value).toBe('#ffffff');
  });

  it('does not repaint when nothing changed', () => {
    // Repainting a camera background every minute would restart its stream.
    const frigate = { snapshotUrl: (camera) => `/api/frigate/snapshot/${camera}` };
    make({ frigate, isNight: () => false }).apply({
      kind: 'camera', value: 'camera.frontdoor', blur: 0, dim: 0,
    });
    const first = target.querySelector('.hd-background--camera');

    vi.advanceTimersByTime(60_000);
    expect(target.querySelector('.hd-background--camera')).toBe(first);
  });
});

describe('a reconnect hello re-applies the same background', () => {
  /* apply() used to null the paint key unconditionally, so every hello — every
   * reconnect — tore the layer down and rebuilt it: a camera backdrop became a
   * fresh empty <img> with no src until its next frame decoded, the whole wall
   * blinking on a backend deploy or a Wi-Fi blip. */
  it('does not rebuild the layer when the record is unchanged', () => {
    const frigate = { snapshotUrl: (camera) => `/api/frigate/snapshot/${camera}` };
    const background = { kind: 'camera', value: 'camera.frontdoor', blur: 0, dim: 0 };
    make({ frigate, isNight: () => false }).apply(background);
    const first = target.querySelector('.hd-background--camera');
    expect(first).not.toBeNull();

    // The same record, as a fresh object — a reconnect hello re-parses JSON.
    host.apply({ ...background });
    expect(target.querySelector('.hd-background--camera')).toBe(first);
  });

  it('still repaints when only the night variant changed', () => {
    // The paint key deliberately omits night_variant, so the apply comparison
    // must not: an edit to the 2am wallpaper has to land.
    make({ isNight: () => true }).apply({ kind: 'solid', value: 'navy', blur: 0, dim: 0 });
    expect(target.style.background).toBe('navy');

    host.apply({
      kind: 'solid', value: 'navy', blur: 0, dim: 0,
      night_variant: { kind: 'solid', value: 'black', blur: 0, dim: 0 },
    });
    expect(target.style.background).toBe('black');
  });

  it('an unchanged re-apply leaves the variant clock running', () => {
    // The early return must sit after the timer arms, or the first apply of a
    // record equal to the current one would leave the minute check dead.
    let night = false;
    const background = {
      kind: 'solid', value: 'navy', blur: 0, dim: 0,
      night_variant: { kind: 'solid', value: 'black', blur: 0, dim: 0 },
    };
    make({ isNight: () => night }).apply(background);
    host.apply({ ...background, night_variant: { ...background.night_variant } });

    night = true;
    vi.advanceTimersByTime(60_000);
    expect(target.style.background).toBe('black');
  });
});

describe('value validation (FR-SEC-6)', () => {
  it.each([
    '#fff',
    '#101418',
    'rgba(0,0,0,0.5)',
    'hsl(210 40% 12%)',
    'rebeccapurple',
  ])('accepts colour %s', (value) => {
    expect(cssColour(value)).not.toBeNull();
  });

  it.each([
    'url(https://evil.example/x.png)',
    'red; background-image: url(x)',
    'expression(alert(1))',
    '',
    null,
    42,
  ])('rejects colour %s', (value) => {
    expect(cssColour(value)).toBeNull();
  });

  it('accepts a plain gradient', () => {
    expect(cssGradient('linear-gradient(180deg, #000, #fff)')).not.toBeNull();
    expect(cssGradient('radial-gradient(circle, #000, #fff)')).not.toBeNull();
  });

  it.each([
    'linear-gradient(180deg, #000, url(https://evil.example/x.png))',
    'linear-gradient(#000, #fff); } body { display:none } .x {',
    '@import url(evil.css)',
    'expression(alert(1))',
    'not-a-gradient',
  ])('rejects gradient %s', (value) => {
    expect(cssGradient(value)).toBeNull();
  });

  it('an unsafe image URL renders nothing rather than being set', () => {
    make().apply({ kind: 'image', value: 'javascript:alert(1)', blur: 0, dim: 0 });
    expect(target.querySelector('.hd-background')).toBeNull();
  });

  it('clamps out-of-range blur and dim', () => {
    make().apply({ kind: 'image', value: '/x.jpg', blur: 9999, dim: -50 });
    const layer = target.querySelector('.hd-background');
    expect(layer.classList.contains('is-dimmed')).toBe(false);
    expect(layer.style.filter).toBe('blur(20px)');
  });
});

describe('defaultIsNight', () => {
  it('treats late evening and early morning as night', () => {
    expect(defaultIsNight(new Date('2026-07-26T22:30:00'))).toBe(true);
    expect(defaultIsNight(new Date('2026-07-26T03:00:00'))).toBe(true);
    expect(defaultIsNight(new Date('2026-07-26T14:00:00'))).toBe(false);
    expect(defaultIsNight(new Date('2026-07-26T07:00:00'))).toBe(false);
  });
});

describe('teardown', () => {
  it('destroy removes the layer and stops the timer', () => {
    make().apply({ kind: 'image', value: '/x.jpg', blur: 0, dim: 0 });
    expect(target.querySelector('.hd-background')).not.toBeNull();

    host.destroy();
    expect(target.querySelector('.hd-background')).toBeNull();
  });

  it('applying null clears the background', () => {
    make().apply({ kind: 'image', value: '/x.jpg', blur: 0, dim: 0 });
    host.apply(null);
    expect(target.querySelector('.hd-background')).toBeNull();
  });
});

describe('deciding it is night', () => {
  const at = (hour) => new Date(2026, 6, 25, hour, 0, 0);

  it('asks the house rather than the clock', () => {
    // A fixed 21:00 is wrong by two hours twice a year: in December the room is
    // dark at five, and in June it is broad daylight at nine.
    const isNight = nightDecider('auto', () => ({ 'sun.sun': { state: 'below_horizon' } }));
    expect(isNight(at(19))).toBe(true);

    const isDay = nightDecider('auto', () => ({ 'sun.sun': { state: 'above_horizon' } }));
    expect(isDay(at(21))).toBe(false);
  });

  it('falls back to the clock before the sun has arrived', () => {
    // A panel that has just connected has no states yet, and a dashboard that
    // refused to have an opinion until then would flash light then dark.
    const isNight = nightDecider('auto', () => ({}));
    expect(isNight(at(23))).toBe(true);
    expect(isNight(at(12))).toBe(false);
  });

  it('does not read an unavailable sun as darkness', () => {
    // `unavailable` is not night. Treating it as such blacks out a panel every
    // time the sun integration reloads.
    for (const state of ['unavailable', 'unknown', undefined]) {
      const decide = nightDecider('auto', () => ({ 'sun.sun': { state } }));
      expect(decide(at(12))).toBe(false);
    }
  });

  it('pins day for a room that is never dark', () => {
    // A panel above a desk used only in the evening should not dim while
    // somebody is working at it.
    const isNight = nightDecider('day', () => ({ 'sun.sun': { state: 'below_horizon' } }));
    expect(isNight(at(3))).toBe(false);
  });

  it('pins night for a room that is never light', () => {
    // A windowless hallway is dark at noon.
    const isNight = nightDecider('night', () => ({ 'sun.sun': { state: 'above_horizon' } }));
    expect(isNight(at(12))).toBe(true);
  });

  it('treats an unknown mode as auto rather than as nothing', () => {
    const isNight = nightDecider(undefined, () => ({ 'sun.sun': { state: 'below_horizon' } }));
    expect(isNight(at(12))).toBe(true);
  });

  it('re-reads the states each time rather than closing over them', () => {
    // The sun sets while the panel is running. A decider that captured the
    // states at construction would hold the daytime answer until a reload.
    let states = { 'sun.sun': { state: 'above_horizon' } };
    const isNight = nightDecider('auto', () => states);
    expect(isNight(at(12))).toBe(false);
    states = { 'sun.sun': { state: 'below_horizon' } };
    expect(isNight(at(12))).toBe(true);
  });
});

describe('chrome drawn on top of a background', () => {
  it('marks the surface, so the chrome can stop assuming the theme', () => {
    // Section headings take their colour from the theme, which is right until
    // somebody puts a photograph behind them. A light theme's headings are
    // dark text; on the first real background this panel ever had, they
    // vanished completely.
    const target = document.createElement('div');
    const host = new BackgroundHost(target, { isNight: () => false });

    host.apply({ kind: 'image', value: 'img_house', blur: 0, dim: 0 });
    expect(target.dataset.background).toBe('image');
    host.destroy();
  });

  it('names the kind, not just that there is one', () => {
    // A gradient and a photograph need different amounts of help, and the
    // stylesheet can only tell them apart if the mark says which.
    const target = document.createElement('div');
    const host = new BackgroundHost(target, { isNight: () => false });
    host.apply({ kind: 'solid', value: '#101014', blur: 0, dim: 0 });
    expect(target.dataset.background).toBe('solid');
    host.destroy();
  });

  it('takes the mark off when the background is cleared', () => {
    // Otherwise a dashboard that had its background removed keeps white
    // headings on the theme's own pale ground — invisible the other way round.
    const target = document.createElement('div');
    const host = new BackgroundHost(target, { isNight: () => false });

    host.apply({ kind: 'image', value: 'img_house', blur: 0, dim: 0 });
    host.apply({ kind: 'solid', value: '', blur: 0, dim: 0 });

    expect(target.dataset.background).toBeUndefined();
    host.destroy();
  });
});

describe('where the picture is painted, and where it is marked', () => {
  it('paints into one element and marks another', () => {
    // These have to be different. The picture needs a layer the renderer will
    // not wipe on its next `replaceChildren`; the marker has to be an
    // *ancestor* of the tiles, because that is the only place a
    // `[data-background] .hd-tile` rule can be written from.
    const backdrop = document.createElement('div');
    const canvas = document.createElement('div');
    const host = new BackgroundHost(backdrop, { isNight: () => false, markerTarget: canvas });

    host.apply({ kind: 'image', value: 'img_house', blur: 0, dim: 0 });

    expect(canvas.dataset.background).toBe('image');
    expect(backdrop.dataset.background).toBeUndefined();
    expect(backdrop.querySelector('.hd-background--image')).not.toBeNull();
    host.destroy();
  });

  it('marks the painted element when no separate marker is given', () => {
    const target = document.createElement('div');
    const host = new BackgroundHost(target, { isNight: () => false });
    host.apply({ kind: 'image', value: 'img_house', blur: 0, dim: 0 });
    expect(target.dataset.background).toBe('image');
    host.destroy();
  });
});

/**
 * The wallpaper follows the board's phase, not its own private clock.
 *
 * This was the last surface with an independent opinion about what time it is,
 * and the consequences looked like bugs rather than settings: a kitchen held in
 * `day` by its own lux sensor — the lights are on, so a dark palette under them
 * would be glare — still swapped to its night wallpaper at sunset, leaving light
 * tiles on a dark ground.
 */
describe('one phase decides the wallpaper too', () => {
  const board = {
    kind: 'solid',
    value: '#ffffff',
    blur: 0,
    dim: 0,
    night_variant: { kind: 'solid', value: '#000000', blur: 0, dim: 0 },
  };

  it('takes its answer from whatever it was given, and follows it live', () => {
    // The runtime hands it `() => theme.phase !== 'day'`, so a phase move is a
    // wallpaper move — this pins that a *changed* answer is acted on without
    // waiting for the minute timer.
    let night = false;
    const target = document.createElement('div');
    const host = new BackgroundHost(target, { isNight: () => night });

    host.apply(board);
    expect(host.activeBackground().value).toBe('#ffffff');

    night = true;
    host.refresh();
    expect(host.activeBackground().value).toBe('#000000');
    expect(target.style.background).toBe('rgb(0, 0, 0)');

    night = false;
    host.refresh();
    expect(target.style.background).toBe('rgb(255, 255, 255)');
    host.destroy();
  });

  it('leaves a board with no night variant alone whatever the phase', () => {
    const target = document.createElement('div');
    const host = new BackgroundHost(target, { isNight: () => true });
    host.apply({ kind: 'solid', value: '#ffffff', blur: 0, dim: 0 });
    expect(host.activeBackground().value).toBe('#ffffff');
    host.destroy();
  });
});

describe('the photo\'s rendition follows the glass', () => {
  it('asks for sd at 1280 px or less in device pixels, hd above', () => {
    expect(photoSize({ innerWidth: 1280, innerHeight: 720, devicePixelRatio: 1 })).toBe('sd');
    expect(photoSize({ innerWidth: 1920, innerHeight: 1080, devicePixelRatio: 1 })).toBe('hd');
    expect(photoSize({ innerWidth: 1005, innerHeight: 601, devicePixelRatio: 2 })).toBe('hd');
    expect(photoSize({})).toBe('hd');
    expect(photoUrl('u/a', 'sd')).toBe('/api/wallpapers/img/u/a?size=sd');
  });
});

describe('a reload starts on the photo it left', () => {
  it('puts the remembered photo up at once, keeps the boot ground until it decodes, and continues from it', async () => {
    const url = photoUrl('u/abc123');
    localStorage.setItem(`hd-wall-last:${location.pathname}`, JSON.stringify({ url, shade: 0.4 }));
    document.documentElement.classList.add('hd-wall-boot');
    let resolveDecode;
    const hadDecode = Object.prototype.hasOwnProperty.call(HTMLImageElement.prototype, 'decode');
    const before = HTMLImageElement.prototype.decode;
    HTMLImageElement.prototype.decode = () => new Promise((resolve) => { resolveDecode = resolve; });
    const fetched = vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true, json: async () => ({ photos: ['u/abc123', 'u/def456'] }),
    });
    const target = document.createElement('div');
    document.body.append(target);
    const host = new BackgroundHost(target, { isNight: () => false });
    host.apply({ kind: 'album', value: 'fb8a7fbf3d', blur: 0, dim: 0 });
    const first = target.querySelector('.hd-album__photo');
    expect(first.getAttribute('src')).toBe(url);
    expect(first.classList.contains('is-instant')).toBe(true);
    // Still the boot ground until the remembered photo has decoded.
    expect(document.documentElement.classList.contains('hd-wall-boot')).toBe(true);
    resolveDecode();
    await vi.advanceTimersByTimeAsync(0);
    expect(document.documentElement.classList.contains('hd-wall-boot')).toBe(false);
    // The album still has it: no swap at boot.
    await vi.advanceTimersByTimeAsync(0);
    expect(target.querySelectorAll('.hd-album__photo').length).toBe(1);
    host.apply({ kind: 'solid', value: '' });
    expect(localStorage.getItem(`hd-wall-last:${location.pathname}`)).toBeNull();
    if (hadDecode) HTMLImageElement.prototype.decode = before;
    else delete HTMLImageElement.prototype.decode;
    fetched.mockRestore();
    target.remove();
  });
});

describe('the album under a dark resting face', () => {
  it('turns the photo while nobody can see it, at once, so a wake shows no crossfade', async () => {
    localStorage.clear();
    const hadDecode = Object.prototype.hasOwnProperty.call(HTMLImageElement.prototype, 'decode');
    const before = HTMLImageElement.prototype.decode;
    HTMLImageElement.prototype.decode = () => Promise.resolve();
    const fetched = vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true, json: async () => ({ photos: ['u/a', 'u/b', 'u/c'] }),
    });
    const target = document.createElement('div');
    document.body.append(target);
    const host = new BackgroundHost(target, { isNight: () => false });
    host.apply({ kind: 'album', value: 'fb8a7fbf3d', blur: 0, dim: 0 });
    await vi.advanceTimersByTimeAsync(0);
    const shown = () => [...target.querySelectorAll('.hd-album__photo')].at(-1);
    const atRest = shown().getAttribute('src');
    setResting(true);
    await vi.advanceTimersByTimeAsync(ALBUM_ROTATE_MS);
    const turned = shown();
    expect(turned.getAttribute('src')).not.toBe(atRest);
    expect(turned.classList.contains('is-instant')).toBe(true);
    // Waking owes nothing: no second change at the moment of the first look.
    setResting(false);
    await vi.advanceTimersByTimeAsync(0);
    expect(shown()).toBe(turned);
    host.destroy();
    if (hadDecode) HTMLImageElement.prototype.decode = before;
    else delete HTMLImageElement.prototype.decode;
    fetched.mockRestore();
    target.remove();
  });
});

describe('the album pace', () => {
  it('turns at the screensaver profile\'s interval when the board carries one', async () => {
    localStorage.clear();
    const hadDecode = Object.prototype.hasOwnProperty.call(HTMLImageElement.prototype, 'decode');
    const before = HTMLImageElement.prototype.decode;
    HTMLImageElement.prototype.decode = () => Promise.resolve();
    const fetched = vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true, json: async () => ({ photos: ['u/a', 'u/b', 'u/c'] }),
    });
    const target = document.createElement('div');
    document.body.append(target);
    const host = new BackgroundHost(target, { isNight: () => false });
    host.apply({ kind: 'album', value: 'family', blur: 0, dim: 0, interval_seconds: 30 });
    await vi.advanceTimersByTimeAsync(0);
    const shown = () => [...target.querySelectorAll('.hd-album__photo')].at(-1).getAttribute('src');
    const first = shown();
    await vi.advanceTimersByTimeAsync(29_000);
    expect(shown()).toBe(first);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(shown()).not.toBe(first);
    host.destroy();
    if (hadDecode) HTMLImageElement.prototype.decode = before;
    else delete HTMLImageElement.prototype.decode;
    fetched.mockRestore();
    target.remove();
  });

  it('follows the board\'s own rotate_minutes over the screensaver\'s pace, and 0 never turns', async () => {
    localStorage.clear();
    const hadDecode = Object.prototype.hasOwnProperty.call(HTMLImageElement.prototype, 'decode');
    const before = HTMLImageElement.prototype.decode;
    HTMLImageElement.prototype.decode = () => Promise.resolve();
    const fetched = vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true, json: async () => ({ photos: ['u/a', 'u/b', 'u/c'] }),
    });
    const target = document.createElement('div');
    document.body.append(target);
    const host = new BackgroundHost(target, { isNight: () => false });
    const shown = () => [...target.querySelectorAll('.hd-album__photo')].at(-1).getAttribute('src');

    host.apply({ kind: 'album', value: 'family', blur: 0, dim: 0, interval_seconds: 30, rotate_minutes: 5 });
    await vi.advanceTimersByTimeAsync(0);
    const first = shown();
    await vi.advanceTimersByTimeAsync(4 * 60_000);
    expect(shown()).toBe(first); // not the screensaver's 30 s
    await vi.advanceTimersByTimeAsync(61_000);
    expect(shown()).not.toBe(first);

    host.apply({ kind: 'album', value: 'family', blur: 0, dim: 0, interval_seconds: 30, rotate_minutes: 0 });
    await vi.advanceTimersByTimeAsync(0);
    const kept = shown();
    // A day, the six-hourly re-list included: still the same photo.
    await vi.advanceTimersByTimeAsync(24 * 60 * 60_000);
    expect(shown()).toBe(kept);

    host.destroy();
    if (hadDecode) HTMLImageElement.prototype.decode = before;
    else delete HTMLImageElement.prototype.decode;
    fetched.mockRestore();
    target.remove();
  });

  it('reads the pace: board minutes, then the screensaver seconds, then a quarter hour', () => {
    expect(albumRotateMs({ rotate_minutes: 30, interval_seconds: 20 })).toBe(30 * 60_000);
    expect(albumRotateMs({ rotate_minutes: 0, interval_seconds: 20 })).toBe(0);
    expect(albumRotateMs({ rotate_minutes: null, interval_seconds: 20 })).toBe(20_000);
    expect(albumRotateMs({ rotate_minutes: 99999 })).toBe(1440 * 60_000);
    expect(albumRotateMs({})).toBe(ALBUM_ROTATE_MS);
  });
});

describe('the album crossfade never leaves the wall empty (audit L5)', () => {
  const proto = HTMLImageElement.prototype;
  const had = Object.prototype.hasOwnProperty.call(proto, 'decode');
  const before = proto.decode;
  let fetched;

  beforeEach(() => {
    localStorage.clear();
    proto.decode = () => Promise.resolve();
    fetched = vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true, json: async () => ({ photos: ['u/a', 'u/b', 'u/c'] }),
    });
  });

  afterEach(() => {
    if (had) proto.decode = before;
    else delete proto.decode;
    fetched.mockRestore();
    vi.unstubAllGlobals();
  });

  const photos = () => [...target.querySelectorAll('.hd-album__photo')];
  const visible = () => photos().filter((img) => img.classList.contains('is-in'));

  it('keeps the old photo while the frame that starts the fade has not come, then puts the new one up first', async () => {
    make({ isNight: () => false });
    host.apply({ kind: 'album', value: 'family', blur: 0, dim: 0 });
    await vi.advanceTimersByTimeAsync(0);
    // The frames are throttled from here on: nothing scheduled for a frame runs.
    vi.stubGlobal('requestAnimationFrame', () => 0);
    const up = photos().at(-1);
    await vi.advanceTimersByTimeAsync(ALBUM_ROTATE_MS);
    expect(photos().length).toBe(2);
    for (let t = 0; t < 2000; t += 100) {
      expect(visible().length).toBeGreaterThan(0);
      await vi.advanceTimersByTimeAsync(100);
    }
    expect(photos()).toHaveLength(1);
    expect(photos()[0]).not.toBe(up);
    expect(photos()[0].classList.contains('is-in')).toBe(true);
  });

  it('takes the old photo off at the end of the new one\'s fade', async () => {
    make({ isNight: () => false });
    host.apply({ kind: 'album', value: 'family', blur: 0, dim: 0 });
    await vi.advanceTimersByTimeAsync(0);
    vi.stubGlobal('requestAnimationFrame', (fn) => { fn(); return 1; });
    await vi.advanceTimersByTimeAsync(ALBUM_ROTATE_MS);
    expect(photos()).toHaveLength(2);
    const next = photos().at(-1);
    const end = new Event('transitionend');
    end.propertyName = 'opacity';
    next.dispatchEvent(end);
    expect(photos()).toEqual([next]);
  });
});

describe('the album draws the glass again when the old photo leaves (core/glass.js)', () => {
  it('asks for a refresh at the end of the crossfade', async () => {
    const { _resetGlass } = await import('../core/glass.js');
    _resetGlass();
    localStorage.clear();
    const proto = HTMLImageElement.prototype;
    const had = Object.prototype.hasOwnProperty.call(proto, 'decode');
    const before = proto.decode;
    proto.decode = () => Promise.resolve();
    const fetched = vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true, json: async () => ({ photos: ['u/a', 'u/b'] }),
    });
    try {
      make({ isNight: () => false });
      host.apply({ kind: 'album', value: 'family', blur: 0, dim: 0 });
      await vi.advanceTimersByTimeAsync(0);
      vi.stubGlobal('requestAnimationFrame', (fn) => { fn(); return 1; });
      await vi.advanceTimersByTimeAsync(ALBUM_ROTATE_MS);
      vi.stubGlobal('requestAnimationFrame', () => 0);
      const end = new Event('transitionend');
      end.propertyName = 'opacity';
      [...target.querySelectorAll('.hd-album__photo')].at(-1).dispatchEvent(end);
      expect(document.querySelector('.hd-glass-refresh')).not.toBeNull();
    } finally {
      _resetGlass();
      if (had) proto.decode = before;
      else delete proto.decode;
      fetched.mockRestore();
      vi.unstubAllGlobals();
    }
  });
});
