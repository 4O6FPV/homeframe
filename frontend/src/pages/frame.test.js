import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import frameWidget, { createFrameFace } from './frame.js';
import { sendToFrame } from '../core/frame-bus.js';
import { captionText } from './frame-corner.js';
import { isWindowPage } from '../runtime/renderer.js';
import lazyFrame, { loadFrame } from './frame-widget.js';

const photos = (...ids) => ids.map((id) => ({
  id, url: `/api/wallpapers/img/${id.replace('_', '/')}?size=hd`,
  tone: { bl: [0.9, 0.1, '#202010', '#f0f0e0'] },
}));

function makeApi(list, extra = {}) {
  return {
    manifests: 0,
    async getPhotoManifest() {
      this.manifests += 1;
      return { photos: list, interval_seconds: 10 };
    },
    getPhotoInfo: vi.fn(async () => ({ taken: '2024-07-04', place: 'Portland, Oregon' })),
    getCalendarEvents: vi.fn(async () => []),
    ...extra,
  };
}

async function settle() {
  for (let i = 0; i < 12; i += 1) await Promise.resolve();
}

const shownSrc = (root) => root.querySelector('.hd-frame__slide.is-shown .hd-frame__photo')?.getAttribute('src');

describe('the Frame', () => {
  let face;

  beforeEach(() => {
    vi.useFakeTimers();
    document.documentElement.dataset.tier = 'standard';
  });

  afterEach(() => {
    face?.destroy();
    face = null;
    vi.useRealTimers();
    delete document.documentElement.dataset.tier;
  });

  it('is a whole-glass page, like the window', () => {
    expect(isWindowPage({ widgets: [{ type: 'frame' }] })).toBe(true);
    expect(frameWidget.type).toBe('frame');
  });

  it('is loaded only when a Frame draws, into its own host', async () => {
    const host = lazyFrame.render({ config: {}, api: makeApi([]), states: {} });
    expect(host.classList.contains('hd-frame-host')).toBe(true);
    await loadFrame();
    // Its stylesheet first (no load event in jsdom: the wait gives up at 3 s).
    await vi.advanceTimersByTimeAsync(3000);
    await settle();
    expect(host.querySelector('.hd-frame')).not.toBeNull();
    expect(document.head.querySelector('link[data-hd-frame]')).not.toBeNull();
    host._destroy();
    expect(document.documentElement.classList.contains('hd-display-only')).toBe(false);
  });

  it('shows the first photo with its blurred fill, and turns at the pace', async () => {
    face = createFrameFace({ config: { interval_seconds: 30, order: 'album' }, api: makeApi(photos('u_a', 'u_b')) });
    await settle();
    expect(shownSrc(face.root)).toBe('/api/wallpapers/img/u/a?size=hd');
    const fill = face.root.querySelector('.hd-frame__slide.is-shown .hd-frame__fill');
    expect(fill.getAttribute('src')).toBe('/api/wallpapers/img/u/a?size=blur');
    // The manifest's pace (10 s) wins over the config's.
    await vi.advanceTimersByTimeAsync(10_000);
    await settle();
    expect(shownSrc(face.root)).toBe('/api/wallpapers/img/u/b?size=hd');
  });

  describe('photo rules (#122)', () => {
    it('walks the server\'s order, says what it shows, and asks again when the round is over', async () => {
      const reportPhotosShown = vi.fn(async () => ({ ok: true }));
      const rounds = [photos('u_a', 'u_b'), photos('u_b', 'u_a')];
      const api = makeApi([], {
        reportPhotosShown,
        async getPhotoManifest() {
          this.manifests += 1;
          return { photos: rounds[Math.min(this.manifests - 1, 1)], interval_seconds: 10, ordered: true, report: true };
        },
      });
      // A shuffling Frame: the manifest's `ordered` wins.
      face = createFrameFace({ config: { order: 'shuffle', pair_portraits: false }, api });
      await settle();
      expect(shownSrc(face.root)).toBe('/api/wallpapers/img/u/a?size=hd');
      expect(reportPhotosShown).toHaveBeenLastCalledWith(['u_a']);
      await vi.advanceTimersByTimeAsync(10_000);
      await settle();
      expect(shownSrc(face.root)).toBe('/api/wallpapers/img/u/b?size=hd');
      expect(reportPhotosShown).toHaveBeenLastCalledWith(['u_b']);
      expect(api.manifests).toBe(1);
      // Every photo has had its turn: the next round is the server's to order.
      await vi.advanceTimersByTimeAsync(10_000);
      await settle();
      await settle();
      expect(api.manifests).toBe(2);
      // It opens with u_b, the photo on the glass: the other one goes first.
      expect(shownSrc(face.root)).toBe('/api/wallpapers/img/u/a?size=hd');
      expect(reportPhotosShown).toHaveBeenLastCalledWith(['u_a']);
      expect(reportPhotosShown).toHaveBeenCalledTimes(3);
    });

    it('says nothing to the server unless the manifest asks', async () => {
      const reportPhotosShown = vi.fn();
      face = createFrameFace({ config: { order: 'album' }, api: makeApi(photos('u_a', 'u_b'), { reportPhotosShown }) });
      await settle();
      await vi.advanceTimersByTimeAsync(10_000);
      await settle();
      expect(reportPhotosShown).not.toHaveBeenCalled();
    });

    it('says a memory in the corner, with or without captions', async () => {
      const list = [{ ...photos('i_a')[0], memory: { kind: 'this_day', year: 2021, years: 5 } }, ...photos('i_b')];
      const api = makeApi(list);
      face = createFrameFace({ config: { order: 'album', pair_portraits: false, extras: { time: true, memories: true } }, api });
      await settle();
      await vi.advanceTimersByTimeAsync(2000);
      const caption = face.root.querySelector('.hd-frame__caption');
      expect(caption.textContent).toBe('On this day · 2021');
      // No captions asked for: Immich is not asked when the photo was taken.
      expect(api.getPhotoInfo).not.toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(10_000);
      await settle();
      await vi.advanceTimersByTimeAsync(2000);
      expect(caption.textContent).toBe('');
    });
  });

  describe('video clips (#83)', () => {
    let restore;
    beforeEach(() => {
      const proto = HTMLMediaElement.prototype;
      const was = { canPlayType: proto.canPlayType, play: proto.play, pause: proto.pause, load: proto.load };
      proto.canPlayType = () => 'probably';
      proto.play = vi.fn(() => Promise.resolve());
      proto.pause = vi.fn();
      proto.load = () => {};
      restore = () => Object.assign(proto, was);
    });
    afterEach(() => restore());
    const withClip = () => [
      { id: 'v_a', url: '/api/wallpapers/img/v/a?size=hd', video: '/api/wallpapers/video/a', seconds: 6 },
      ...photos('u_b'),
    ];

    it('plays a clip muted over its poster, and moves on when it ends', async () => {
      const api = makeApi(withClip());
      face = createFrameFace({ config: { order: 'album', extras: { caption: true } }, api });
      await settle();
      expect(shownSrc(face.root)).toBe('/api/wallpapers/img/v/a?size=hd');
      const clip = face.root.querySelector('.hd-frame__slide.is-shown .hd-frame__clip');
      expect(clip.getAttribute('src')).toBe('/api/wallpapers/video/a');
      expect(clip.muted).toBe(true);
      // A clip's caption is Immich's, like a photo's.
      expect(api.getPhotoInfo).toHaveBeenCalledWith('v', 'a');
      clip.dispatchEvent(new Event('playing'));
      // The photo pace (10 s) does not cut it short.
      await vi.advanceTimersByTimeAsync(10_000);
      await settle();
      expect(shownSrc(face.root)).toBe('/api/wallpapers/img/v/a?size=hd');
      clip.dispatchEvent(new Event('ended'));
      await settle();
      expect(shownSrc(face.root)).toBe('/api/wallpapers/img/u/b?size=hd');
      // Unloaded once the change away from it is done.
      await vi.advanceTimersByTimeAsync(2000);
      expect(clip.hasAttribute('src')).toBe(false);
    });

    it('pauses and resumes a playing clip with the Frame', async () => {
      face = createFrameFace({ config: { order: 'album' }, api: makeApi(withClip()) });
      await settle();
      const clip = face.root.querySelector('.hd-frame__slide.is-shown .hd-frame__clip');
      clip.dispatchEvent(new Event('playing'));
      sendToFrame({ type: 'frame', action: 'pause' });
      expect(HTMLMediaElement.prototype.pause).toHaveBeenCalled();
      sendToFrame({ type: 'frame', action: 'resume' });
      expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(2);
    });

    it('leaves clips out on a weak screen', async () => {
      document.documentElement.dataset.tier = 'low';
      face = createFrameFace({ config: { order: 'album' }, api: makeApi(withClip()) });
      await settle();
      expect(shownSrc(face.root)).toBe('/api/wallpapers/img/u/b?size=hd');
    });
  });

  it('is display only: no cursor, nothing to press', async () => {
    face = createFrameFace({ config: {}, api: makeApi(photos('u_a')) });
    expect(document.documentElement.classList.contains('hd-display-only')).toBe(true);
    expect(face.root.querySelectorAll('button, a, [tabindex]')).toHaveLength(0);
    face.destroy();
    face = null;
    expect(document.documentElement.classList.contains('hd-display-only')).toBe(false);
  });

  it('writes dark words over a light corner, on a scrim of the photo\'s own color', async () => {
    face = createFrameFace({ config: { corner: 'bottom_left' }, api: makeApi(photos('u_a')) });
    await settle();
    await vi.advanceTimersByTimeAsync(2000);
    expect(face.root.dataset.ink).toBe('dark');
    const scrim = face.root.querySelector('.hd-frame__slide.is-shown .hd-frame__scrim');
    expect(scrim.style.getPropertyValue('--hd-frame-scrim')).toBe('#f0f0e0');
  });

  it('pauses, resumes and steps when told', async () => {
    face = createFrameFace({ config: { order: 'album' }, api: makeApi(photos('u_a', 'u_b', 'u_c')) });
    await settle();
    sendToFrame({ type: 'frame', action: 'pause' });
    await vi.advanceTimersByTimeAsync(60_000);
    await settle();
    expect(shownSrc(face.root)).toContain('u/a');
    expect(face.root.classList.contains('is-paused')).toBe(true);
    sendToFrame({ type: 'frame', action: 'next' });
    await settle();
    expect(shownSrc(face.root)).toContain('u/b');
    await vi.advanceTimersByTimeAsync(3000);
    sendToFrame({ type: 'frame', action: 'previous' });
    await settle();
    expect(shownSrc(face.root)).toContain('u/a');
    sendToFrame({ type: 'frame', action: 'resume' });
    expect(face.root.classList.contains('is-paused')).toBe(false);
  });

  it('starts paused when the server says it is', async () => {
    face = createFrameFace({ config: { paused: true, order: 'album' }, api: makeApi(photos('u_a', 'u_b')) });
    await settle();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(shownSrc(face.root)).toContain('u/a');
  });

  it('dims itself where the screen has no backlight to set, and not where it has', async () => {
    face = createFrameFace({ config: { page_dims: true, brightness: 100 }, api: makeApi([]) });
    const dim = face.root.querySelector('.hd-frame__dim');
    expect(dim.style.opacity).toBe('0');
    sendToFrame({ type: 'brightness', percent: 20 });
    expect(dim.style.opacity).toBe('0.8');
    sendToFrame({ type: 'screen_power', on: true });
    expect(dim.style.opacity).toBe('0');
    face.destroy();
    face = createFrameFace({ config: { page_dims: false }, api: makeApi([]) });
    sendToFrame({ type: 'brightness', percent: 20 });
    expect(face.root.querySelector('.hd-frame__dim').style.opacity).toBe('0');
  });

  it('puts two portraits side by side on a wide screen, and counts both as shown', async () => {
    const list = [
      { id: 'u_p1', url: '/p1?size=hd', aspect: 0.75 },
      { id: 'u_l', url: '/l?size=hd', aspect: 1.5 },
      { id: 'u_p2', url: '/p2?size=hd', aspect: 0.7 },
    ];
    face = createFrameFace({ config: { order: 'album' }, api: makeApi(list) });
    await settle();
    const shown = face.root.querySelector('.hd-frame__slide.is-shown');
    expect(shown.dataset.pair).toBe('1');
    expect(shown.querySelector('.hd-frame__photo--second').getAttribute('src')).toBe('/p2?size=hd');
    await vi.advanceTimersByTimeAsync(10_000);
    await settle();
    expect(shownSrc(face.root)).toBe('/l?size=hd');
    face.destroy();
    face = createFrameFace({ config: { order: 'album', pair_portraits: false }, api: makeApi(list) });
    await settle();
    expect(face.root.querySelector('.hd-frame__slide.is-shown').dataset.pair).toBe('');
  });

  it('says so when there are no photos', async () => {
    face = createFrameFace({ config: {}, api: makeApi([]) });
    await settle();
    expect(face.root.classList.contains('is-empty')).toBe(true);
  });

  it('captions an Immich photo with its date and place when asked', async () => {
    const api = makeApi(photos('i_abc'));
    face = createFrameFace({ config: { extras: { time: true, caption: true } }, api });
    await settle();
    await vi.advanceTimersByTimeAsync(2000);
    expect(api.getPhotoInfo).toHaveBeenCalledWith('i', 'abc');
    expect(face.root.querySelector('.hd-frame__caption').textContent).toContain('Portland, Oregon');
  });

  it('shows only the extras it was given', () => {
    face = createFrameFace({ config: { extras: { time: false } }, api: makeApi([]) });
    expect(face.root.querySelector('.hd-frame__corner').classList.contains('is-empty')).toBe(true);
    face.destroy();
    face = createFrameFace({
      config: { extras: { time: true, weather: true } }, api: makeApi([]),
      states: { 'weather.home': { state: 'sunny', attributes: { temperature: 71 } } },
    });
    expect(face.root.querySelector('.hd-frame__weather').textContent).toContain('71°');
    expect(face.root.querySelector('.hd-frame__date')).toBeNull();
  });

  it('uses a plain fade when motion is reduced', async () => {
    document.documentElement.dataset.tier = 'low';
    face = createFrameFace({ config: { transition: 'slide' }, api: makeApi(photos('u_a')) });
    await settle();
    expect(face.root.dataset.transition).toBe('crossfade');
  });
});

describe('captionText', () => {
  it('says the date, and the place when there is one', () => {
    expect(captionText({ taken: '2024-07-04', place: 'Portland, Oregon' }, 'en-US'))
      .toBe('July 4, 2024 · Portland, Oregon');
    expect(captionText({ taken: '2024-07-04', place: null }, 'en-US')).toBe('July 4, 2024');
    expect(captionText(null)).toBe('');
  });
});
