import { afterEach, describe, expect, it, vi } from 'vitest';
import { CLIP_MOST_SECONDS, canPlayClips, clipMs, playable, playClip } from './clips.js';

/** A document whose <video> says it can (or cannot) play H.264. */
function docWith({ tier = 'standard', h264 = true } = {}) {
  const doc = document.implementation.createHTMLDocument('t');
  doc.documentElement.dataset.tier = tier;
  const make = doc.createElement.bind(doc);
  doc.createElement = (name) => {
    const node = make(name);
    if (name === 'video') node.canPlayType = () => (h264 ? 'probably' : '');
    return node;
  };
  return doc;
}
const view = (reduced = false) => ({ matchMedia: () => ({ matches: reduced }) });

describe('which screens play clips (#83)', () => {
  it('a capable screen does', () => {
    expect(canPlayClips({ doc: docWith(), view: view(), nav: { deviceMemory: 4 } })).toBe(true);
  });

  it('a weak one does not: low tier, little memory, saving data, reduced motion, no H.264', () => {
    expect(canPlayClips({ doc: docWith({ tier: 'low' }), view: view(), nav: {} })).toBe(false);
    expect(canPlayClips({ doc: docWith(), view: view(), nav: { deviceMemory: 1 } })).toBe(false);
    expect(canPlayClips({ doc: docWith(), view: view(), nav: { connection: { saveData: true } } })).toBe(false);
    expect(canPlayClips({ doc: docWith(), view: view(true), nav: {} })).toBe(false);
    expect(canPlayClips({ doc: docWith({ h264: false }), view: view(), nav: {} })).toBe(false);
  });

  it('a screen that plays none shows the photos alone', () => {
    const photos = [{ id: 'i_a' }, { id: 'v_b', video: '/v/b' }];
    expect(playable(photos, false)).toEqual([{ id: 'i_a' }]);
    expect(playable(photos, true)).toBe(photos);
  });

  it('a clip holds the glass for its length, within the limits', () => {
    expect(clipMs({ seconds: 7.5 })).toBe(7500);
    expect(clipMs({ seconds: 2 })).toBe(5000);
    expect(clipMs({ seconds: 90 })).toBe(CLIP_MOST_SECONDS * 1000);
    expect(clipMs({})).toBe(CLIP_MOST_SECONDS * 1000);
  });
});

describe('playing a clip', () => {
  afterEach(() => vi.useRealTimers());

  it('plays muted and inline, says when it ends, and unloads', async () => {
    const video = document.createElement('video');
    video.play = vi.fn(() => Promise.resolve());
    video.pause = vi.fn();
    const done = vi.fn();
    const stop = playClip(video, { video: '/api/wallpapers/video/a', seconds: 6 }, done);
    expect(video.muted).toBe(true);
    expect(video.playsInline).toBe(true);
    expect(video.getAttribute('src')).toBe('/api/wallpapers/video/a');
    video.dispatchEvent(new Event('playing'));
    expect(video.classList.contains('is-playing')).toBe(true);
    video.dispatchEvent(new Event('ended'));
    video.dispatchEvent(new Event('ended'));
    expect(done).toHaveBeenCalledTimes(1);
    expect(done).toHaveBeenCalledWith(true);
    stop();
    expect(video.hasAttribute('src')).toBe(false);
    expect(video.classList.contains('is-playing')).toBe(false);
  });

  it('gives way when it will not play, or stalls', async () => {
    vi.useFakeTimers();
    const refused = document.createElement('video');
    refused.play = () => Promise.reject(new Error('NotAllowedError'));
    const done = vi.fn();
    playClip(refused, { video: '/v/a' }, done);
    await Promise.resolve();
    await Promise.resolve();
    expect(done).toHaveBeenCalledWith(false);

    const stalled = document.createElement('video');
    stalled.play = () => new Promise(() => {});
    const later = vi.fn();
    playClip(stalled, { video: '/v/b', seconds: 6 }, later);
    vi.advanceTimersByTime(6000 + 1000 + 8000);
    expect(later).toHaveBeenCalledWith(false);
  });

  it('stops at the limit however long the clip is', () => {
    const video = document.createElement('video');
    video.play = () => Promise.resolve();
    const done = vi.fn();
    playClip(video, { video: '/v/a' }, done);
    video.dispatchEvent(new Event('playing'));
    Object.defineProperty(video, 'currentTime', { value: CLIP_MOST_SECONDS, configurable: true });
    video.dispatchEvent(new Event('timeupdate'));
    expect(done).toHaveBeenCalledWith(true);
  });
});

describe('a late stop', () => {
  it('never unloads the clip that came after it on the same player', () => {
    const video = document.createElement('video');
    video.play = () => Promise.resolve();
    const stopFirst = playClip(video, { video: '/v/a' }, () => {});
    playClip(video, { video: '/v/b' }, () => {});
    stopFirst();
    expect(video.getAttribute('src')).toBe('/v/b');
  });
});
