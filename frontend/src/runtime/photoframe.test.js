import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setClockFormat } from '../core/format.js';
import { DWELL_MS, PhotoFrame } from './photoframe.js';
import { sendToFrame } from '../core/frame-bus.js';
import { resetAlerts, setAlerts, setSelfPanel } from '../core/alerts.js';
import { setNowPlayingShown } from '../core/now-playing-pref.js';

/** A manifest the frame can rotate through. */
function album(...ids) {
  return ids.map((id) => ({ id, url: `/api/photos/${id}/file?v=1` }));
}

function makeApi(photos) {
  return {
    calls: 0,
    async getPhotoManifest() {
      this.calls += 1;
      return typeof photos === 'function' ? photos() : photos;
    },
  };
}

/** Flush the microtasks an advance awaits (manifest fetch, decode). */
async function settle() {
  for (let i = 0; i < 6; i += 1) await Promise.resolve();
}

describe('PhotoFrame', () => {
  let frame;

  beforeEach(() => {
    vi.useFakeTimers();
    document.documentElement.dataset.tier = 'standard';
  });

  afterEach(() => {
    frame?.destroy();
    frame = null;
    vi.useRealTimers();
    delete document.documentElement.dataset.tier;
  });

  it('shows the first photo of the manifest order, full-bleed buffers and a clock', async () => {
    frame = new PhotoFrame({ api: makeApi(album('ph_a', 'ph_b')) });
    const root = frame.render();
    await settle();

    // Two buffers: one shown, one waiting to preload the next photo.
    const buffers = root.querySelectorAll('.hd-photoframe__img');
    expect(buffers).toHaveLength(2);
    const shown = root.querySelector('.hd-photoframe__img.is-shown');
    expect(shown.getAttribute('src')).toBe('/api/photos/ph_a/file?v=1');
    expect(root.querySelector('.hd-photoframe__time').textContent).not.toBe('');
  });

  describe('what is playing, under the clock (#202)', () => {
    const playing = (title = 'Birdland') => ({
      'media_player.kitchen': {
        entity_id: 'media_player.kitchen',
        state: 'playing',
        attributes: { friendly_name: 'Kitchen', media_title: title, media_artist: 'Weather Report' },
      },
    });
    const line = (root) => root.querySelector('.hd-photoframe__playing').textContent;

    afterEach(() => {
      setNowPlayingShown(true);
      document.body.replaceChildren();
    });

    it('is one line of words, on the minute with the clock, and nothing when nothing plays', async () => {
      let states = {};
      frame = new PhotoFrame({ api: makeApi(album('ph_a')), getStates: () => states });
      const root = frame.render();
      await settle();
      expect(line(root)).toBe('');
      states = playing();
      frame._paintClock();
      expect(line(root)).toContain('Birdland');
      expect(line(root)).toContain('Weather Report');
      expect(root.querySelectorAll('.hd-photoframe__playing button')).toHaveLength(0);
      states = {};
      frame._paintClock();
      expect(line(root)).toBe('');
    });

    it('goes at once when the screen’s Now Playing is switched off', async () => {
      frame = new PhotoFrame({ api: makeApi(album('ph_a')), getStates: () => playing() });
      const root = frame.render();
      await settle();
      expect(line(root)).toContain('Birdland');
      setNowPlayingShown(false);
      expect(line(root)).toBe('');
      setNowPlayingShown(true);
      expect(line(root)).toContain('Birdland');
    });

    it('leaves it to the now-playing bar where that rides the photos, and says nothing without states', async () => {
      const dock = document.createElement('div');
      dock.className = 'hd-dock';
      document.body.append(dock);
      frame = new PhotoFrame({ api: makeApi(album('ph_a')), getStates: () => playing() });
      const root = frame.render();
      await settle();
      expect(line(root)).toBe('');
      dock.hidden = true;
      frame._paintClock();
      expect(line(root)).toContain('Birdland');
      frame.destroy();
      frame = new PhotoFrame({ api: makeApi(album('ph_a')) });
      expect(line(frame.render())).toBe('');
    });
  });

  it('crops each photo around its focus point, and the middle without one', async () => {
    const photos = [
      { id: 'ph_a', url: '/api/photos/ph_a/file?v=1', focus: '62.5% 30.0%' },
      { id: 'ph_b', url: '/api/photos/ph_b/file?v=1', focus: 'url(evil)' },
    ];
    frame = new PhotoFrame({ api: makeApi({ photos, interval_seconds: 10 }) });
    const root = frame.render();
    await settle();
    const shown = () => root.querySelector('.hd-photoframe__img.is-shown');
    expect(shown().style.objectPosition).toMatch(/^62\.5% 30(\.0)?%$/);
    await vi.advanceTimersByTimeAsync(10_000);
    await settle();
    expect(shown().getAttribute('src')).toBe('/api/photos/ph_b/file?v=1');
    expect(shown().style.objectPosition).toBe('');
  });

  it('says what it shows and starts from the unshown when the manifest asks (#122)', async () => {
    const reportPhotosShown = vi.fn(async () => ({ ok: true }));
    const lists = [album('ph_a', 'ph_b'), album('ph_c', 'ph_a', 'ph_b')];
    const api = {
      calls: 0,
      reportPhotosShown,
      async getPhotoManifest() {
        this.calls += 1;
        return { photos: lists[Math.min(this.calls - 1, 1)], interval_seconds: 10, report: true, ordered: true };
      },
    };
    frame = new PhotoFrame({ api });
    const root = frame.render();
    await settle();
    const shown = () => root.querySelector('.hd-photoframe__img.is-shown').getAttribute('src');
    expect(shown()).toBe('/api/photos/ph_a/file?v=1');
    expect(reportPhotosShown).toHaveBeenLastCalledWith(['ph_a']);
    await vi.advanceTimersByTimeAsync(10_000);
    await settle();
    expect(reportPhotosShown).toHaveBeenLastCalledWith(['ph_b']);
    // The end of the list: the server is asked for the next round, and its
    // first photo (one this wall has not shown) is the next up.
    await vi.advanceTimersByTimeAsync(10_000);
    await settle();
    expect(api.calls).toBe(2);
    expect(shown()).toBe('/api/photos/ph_c/file?v=1');
  });

  it('writes a memory and the caption under the clock, and clears them (#122)', async () => {
    const getPhotoInfo = vi.fn(async () => ({ taken: '2021-12-04', place: null }));
    const photos = [
      { id: 'i_a', url: '/api/wallpapers/img/i/a?size=hd', memory: { kind: 'birthday', name: 'Sam' } },
      { id: 'u_b', url: '/api/wallpapers/img/u/b?size=hd' },
    ];
    frame = new PhotoFrame({ api: { getPhotoInfo, getPhotoManifest: async () => ({ photos, interval_seconds: 10, caption: true }) } });
    const root = frame.render();
    await settle();
    await settle();
    const caption = root.querySelector('.hd-photoframe__caption');
    expect(getPhotoInfo).toHaveBeenCalledWith('i', 'a');
    expect(caption.textContent).toMatch(/^Sam’s birthday · .*2021$/);
    await vi.advanceTimersByTimeAsync(10_000);
    await settle();
    // An upload has no date to say, and no memory: the line is empty.
    expect(caption.textContent).toBe('');
    expect(getPhotoInfo).toHaveBeenCalledTimes(1);
  });

  it('shows a child\'s drawing whole, with whose it is and when (#240)', async () => {
    const getPhotoInfo = vi.fn(async () => ({ taken: '2024-03-14', place: 'Portland, Oregon' }));
    const photos = [
      { id: 'i_d', url: '/api/wallpapers/img/i/d?size=hd', focus: '40% 20%', drawing: { by: 'Mia', month: '2024-03' } },
      { id: 'u_b', url: '/api/wallpapers/img/u/b?size=hd', focus: '40% 20%' },
    ];
    frame = new PhotoFrame({ api: { getPhotoInfo, getPhotoManifest: async () => ({ photos, interval_seconds: 10, caption: true }) } });
    const root = frame.render();
    await settle();
    await settle();
    const shown = () => root.querySelector('.hd-photoframe__img.is-shown');
    expect(shown().classList.contains('is-whole')).toBe(true);
    expect(shown().style.objectPosition).toBe('');
    // Over its own blurred copy, just under it, not bars.
    const fills = () => root.querySelectorAll('.hd-photoframe__fill.is-shown');
    expect(fills()).toHaveLength(1);
    expect(fills()[0].getAttribute('src')).toBe('/api/wallpapers/img/i/d?size=blur');
    expect(fills()[0].nextElementSibling).toBe(shown());
    expect(root.querySelector('.hd-photoframe__caption').textContent).toMatch(/^Mia · .*2024$/);
    // Its own line is its caption: the place is never asked for.
    expect(getPhotoInfo).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(10_000);
    await settle();
    expect(shown().classList.contains('is-whole')).toBe(false);
    expect(shown().style.objectPosition).toBe('40% 20%');
    // A photo fills the glass itself: no fill under it.
    expect(fills()).toHaveLength(0);
    expect(shown().previousElementSibling.hasAttribute('src')).toBe(false);
    expect(root.querySelector('.hd-photoframe__caption').textContent).toBe('');
  });

  it('turns at the screensaver profile\'s pace when the manifest carries one', async () => {
    frame = new PhotoFrame({ api: makeApi({ photos: album('ph_a', 'ph_b'), interval_seconds: 10 }) });
    const root = frame.render();
    await settle();
    const shown = () => root.querySelector('.hd-photoframe__img.is-shown').getAttribute('src');
    expect(shown()).toBe('/api/photos/ph_a/file?v=1');
    await vi.advanceTimersByTimeAsync(10_000);
    await settle();
    expect(shown()).toBe('/api/photos/ph_b/file?v=1');
  });

  it('cross-fades by class, never [hidden] — the global hidden rule kills opacity fades', async () => {
    frame = new PhotoFrame({ api: makeApi(album('ph_a', 'ph_b')) });
    const root = frame.render();
    await settle();

    for (const img of root.querySelectorAll('.hd-photoframe__img')) {
      expect(img.hidden).toBe(false);
      expect(img.hasAttribute('hidden')).toBe(false);
    }
  });

  it('preloads the next photo into the back buffer and swaps on the dwell timer', async () => {
    frame = new PhotoFrame({ api: makeApi(album('ph_a', 'ph_b', 'ph_c')) });
    const root = frame.render();
    await settle();

    vi.advanceTimersByTime(DWELL_MS);
    await settle();

    const shown = root.querySelector('.hd-photoframe__img.is-shown');
    expect(shown.getAttribute('src')).toBe('/api/photos/ph_b/file?v=1');
    // The buffer that was showing is faded, not emptied: it is mid cross-fade
    // and will be the preload target next time.
    const buffers = [...root.querySelectorAll('.hd-photoframe__img')];
    const faded = buffers.find((img) => !img.classList.contains('is-shown'));
    expect(faded.getAttribute('src')).toBe('/api/photos/ph_a/file?v=1');
  });

  describe('video clips (#83)', () => {
    const clipAlbum = () => ({
      photos: [
        { id: 'v_a', url: '/api/wallpapers/img/v/a?size=hd', video: '/api/wallpapers/video/a', seconds: 6 },
        ...album('ph_b'),
      ],
      interval_seconds: 10,
    });
    let restore;
    beforeEach(() => {
      const proto = HTMLMediaElement.prototype;
      const was = { canPlayType: proto.canPlayType, play: proto.play, pause: proto.pause, load: proto.load };
      proto.canPlayType = () => 'probably';
      proto.play = () => Promise.resolve();
      proto.pause = () => {};
      proto.load = () => {};
      restore = () => Object.assign(proto, was);
    });
    afterEach(() => restore());

    it('plays a clip over its poster and moves on when it ends, not at the photo pace', async () => {
      frame = new PhotoFrame({ api: makeApi(clipAlbum()) });
      const root = frame.render();
      await settle();
      const shown = () => root.querySelector('.hd-photoframe__img.is-shown').getAttribute('src');
      const clip = root.querySelector('video.hd-photoframe__clip');
      expect(shown()).toBe('/api/wallpapers/img/v/a?size=hd');
      expect(clip.getAttribute('src')).toBe('/api/wallpapers/video/a');
      expect(clip.muted).toBe(true);
      clip.dispatchEvent(new Event('playing'));
      expect(clip.classList.contains('is-playing')).toBe(true);
      // The photo pace passes: the clip is still playing, so it stays.
      await vi.advanceTimersByTimeAsync(10_000);
      await settle();
      expect(shown()).toBe('/api/wallpapers/img/v/a?size=hd');
      clip.dispatchEvent(new Event('ended'));
      await settle();
      expect(shown()).toBe('/api/photos/ph_b/file?v=1');
      expect(clip.hasAttribute('src')).toBe(false);
    });

    it('a screen too weak for video shows only the photos', async () => {
      document.documentElement.dataset.tier = 'low';
      frame = new PhotoFrame({ api: makeApi(clipAlbum()) });
      const root = frame.render();
      await settle();
      expect(root.querySelector('.hd-photoframe__img.is-shown').getAttribute('src')).toBe('/api/photos/ph_b/file?v=1');
      expect(root.querySelector('video.hd-photoframe__clip').hasAttribute('src')).toBe(false);
    });
  });

  it('walks the album in manifest order, wrapping', async () => {
    frame = new PhotoFrame({ api: makeApi(album('ph_a', 'ph_b')) });
    const root = frame.render();
    await settle();

    vi.advanceTimersByTime(DWELL_MS);
    await settle();
    vi.advanceTimersByTime(DWELL_MS);
    await settle();

    expect(root.querySelector('.is-shown').getAttribute('src'))
      .toBe('/api/photos/ph_a/file?v=1');
  });

  it('moves on at once when the server sends a next-photo directive, and not after it is gone', async () => {
    frame = new PhotoFrame({ api: makeApi(album('ph_a', 'ph_b')) });
    const root = frame.render();
    await settle();
    const before = root.querySelector('.is-shown').getAttribute('src');

    sendToFrame({ type: 'frame', action: 'next' });
    await settle();
    const after = root.querySelector('.is-shown').getAttribute('src');
    expect(after).not.toBe(before);

    frame.destroy();
    sendToFrame({ type: 'frame', action: 'next' });
    await settle();
    expect(root.isConnected).toBe(false);
  });

  it('a single photo is held, not re-faded into itself', async () => {
    frame = new PhotoFrame({ api: makeApi(album('ph_only')) });
    const root = frame.render();
    await settle();

    const before = root.querySelector('.is-shown');
    vi.advanceTimersByTime(DWELL_MS);
    await settle();

    expect(root.querySelector('.is-shown')).toBe(before);
  });

  it('drifts through Ken Burns classes on a tier with transforms to spend', async () => {
    frame = new PhotoFrame({ api: makeApi(album('ph_a', 'ph_b')) });
    const root = frame.render();
    await settle();

    expect(root.querySelector('.is-shown').classList.contains('is-kb-a')).toBe(true);
    vi.advanceTimersByTime(DWELL_MS);
    await settle();
    // Alternated, so consecutive photos drift opposite ways.
    expect(root.querySelector('.is-shown').classList.contains('is-kb-b')).toBe(true);
  });

  it('never adds a transform class on the low tier — motion.js gates it', async () => {
    document.documentElement.dataset.tier = 'low';
    frame = new PhotoFrame({ api: makeApi(album('ph_a', 'ph_b')) });
    const root = frame.render();
    await settle();

    const shown = root.querySelector('.is-shown');
    expect(shown.classList.contains('is-kb-a')).toBe(false);
    expect(shown.classList.contains('is-kb-b')).toBe(false);
  });

  it('an empty album is a clock on black, not an error', async () => {
    frame = new PhotoFrame({ api: makeApi([]) });
    const root = frame.render();
    await settle();

    expect(root.classList.contains('hd-photoframe--empty')).toBe(true);
    expect(root.querySelector('.is-shown')).toBeNull();
    expect(root.querySelector('.hd-photoframe__time').textContent).not.toBe('');
  });

  it('an unreachable server keeps the album it has — null is not "empty"', async () => {
    let healthy = true;
    frame = new PhotoFrame({
      api: makeApi(() => (healthy ? album('ph_a', 'ph_b') : null)),
    });
    const root = frame.render();
    await settle();

    healthy = false;
    vi.advanceTimersByTime(15 * 60 * 1000); // the manifest poll fails
    await settle();
    vi.advanceTimersByTime(DWELL_MS); // and the rotation carries on
    await settle();

    expect(root.classList.contains('hd-photoframe--empty')).toBe(false);
    expect(root.querySelector('.is-shown')).not.toBeNull();
  });

  it('splits the meridiem small beside the digits, like ambient', () => {
    vi.setSystemTime(new Date(2026, 6, 28, 15, 4));
    setClockFormat({ hour12: true });
    frame = new PhotoFrame({ api: makeApi([]) });
    const root = frame.render();

    const ampm = root.querySelector('.hd-photoframe__ampm');
    expect(ampm?.textContent).toBe('pm');
    expect(root.querySelector('.hd-photoframe__time').textContent).toContain('3:04');
  });

  it('the clock drifts between anchors for burn-in', () => {
    frame = new PhotoFrame({ api: makeApi([]) });
    const root = frame.render();
    const clock = root.querySelector('.hd-photoframe__clock');
    const before = clock.style.left + '/' + clock.style.top;

    vi.advanceTimersByTime(5 * 60 * 1000);
    const after = clock.style.left + '/' + clock.style.top;
    expect(after).not.toBe(before);
    // The translate keeps it wholly on screen at any anchor.
    expect(clock.style.transform).toContain('translate');
  });

  it('destroy stops every timer and removes the layer', async () => {
    const api = makeApi(album('ph_a', 'ph_b'));
    frame = new PhotoFrame({ api });
    const root = frame.render();
    document.body.append(root);
    await settle();
    const callsAtDestroy = api.calls;

    frame.destroy();
    expect(root.isConnected).toBe(false);
    vi.advanceTimersByTime(60 * 60 * 1000);
    await settle();
    expect(api.calls).toBe(callsAtDestroy);
    frame = null;
  });
});

describe('PhotoFrame reports the fleet too', () => {
  /* "Idle faces report too": the resting faces are what is on the glass at
   * 04:42, and a panel standing dark is the one fact nobody else will say.
   * D12 puts it in `visibleAlerts()`, so the frame draws it with no change of
   * its own — which is the point of filtering in `core/alerts.js`. */
  let frame;

  beforeEach(() => {
    vi.useFakeTimers();
    resetAlerts();
  });

  afterEach(() => {
    frame?.destroy();
    frame = null;
    resetAlerts();
    vi.useRealTimers();
  });

  const panelAlert = () => ({
    rule_id: 'panel_offline', entity_id: 'panel.bedroom', name: 'Bedroom',
    text: 'Bedroom has stopped reporting', severity: 'warning', seconds: 7500,
  });

  it('says a dark panel, with how long', async () => {
    setAlerts([panelAlert()]);
    frame = new PhotoFrame({ api: makeApi(album('ph_a')) });
    const root = frame.render();
    await settle();

    const chips = [...root.querySelectorAll('.hd-photoframe__alert')];
    expect(chips.map((c) => c.textContent)).toEqual(['Bedroom has stopped reporting · 2 hours']);
  });

  it('never says it about the panel it is resting on', async () => {
    setAlerts([panelAlert()]);
    setSelfPanel('bedroom');
    frame = new PhotoFrame({ api: makeApi(album('ph_a')) });
    const root = frame.render();
    await settle();

    expect(root.querySelectorAll('.hd-photoframe__alert')).toHaveLength(0);
  });
});

describe('PhotoFrame and a decode that never answers (audit M6)', () => {
  let frame;
  const proto = HTMLImageElement.prototype;
  const had = Object.prototype.hasOwnProperty.call(proto, 'decode');
  const before = proto.decode;

  afterEach(() => {
    frame?.destroy();
    frame = null;
    if (had) proto.decode = before;
    else delete proto.decode;
    vi.useRealTimers();
  });

  it('gives the stuck photo up after 20 s and shows the next, not a frozen frame', async () => {
    vi.useFakeTimers();
    proto.decode = function decode() {
      // The first photo's decode hangs for ever (a stalled connection).
      return this.getAttribute('src')?.includes('ph_a') ? new Promise(() => {}) : Promise.resolve();
    };
    frame = new PhotoFrame({ api: makeApi(album('ph_a', 'ph_b')) });
    const root = frame.render();
    await settle();
    expect(root.querySelector('.hd-photoframe__img.is-shown')).toBeNull();
    await vi.advanceTimersByTimeAsync(20_001);
    await settle();
    expect(root.querySelector('.hd-photoframe__img.is-shown').getAttribute('src')).toBe('/api/photos/ph_b/file?v=1');
    expect(frame._advancing).toBe(false);
  });
});
