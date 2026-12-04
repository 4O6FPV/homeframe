/**
 * Short video clips among a Frame's or a screensaver's photos (#83).
 *
 * The server puts a clip in the photo list only when the Frame or screensaver
 * has "Include videos" on (backend api/photos.py `with_clips`): its `url` is
 * a picture (Immich's preview of the clip, the poster) and `video` the clip as
 * Immich transcodes it for playback. This module says whether this screen
 * plays clips at all and for how long each one shows; pages/frame.js and
 * runtime/photoframe.js draw them, muted, over their poster.
 *
 * A weak screen leaves the clips out of its list (it shows only the photos):
 * the low tier (a Pi Zero, a Pi 3, a panel that stepped itself down), a
 * device with 1 GB or less, a browser asked to save data, anyone asking for
 * reduced motion, and a browser that cannot play H.264 in MP4.
 */

import { currentTier, prefersReducedMotion } from './motion.js';

/** The longest any clip plays (the server leaves longer ones out as well:
 *  backend pictures/library.py CLIP_MOST_SECONDS). */
export const CLIP_MOST_SECONDS = 30;
/** The shortest a clip holds the glass, so a two-second clip is not a flicker. */
export const CLIP_LEAST_SECONDS = 5;

/** Whether this screen plays clips. */
export function canPlayClips({ doc = globalThis.document, view = globalThis, nav = globalThis.navigator } = {}) {
  if (currentTier(doc) === 'low') return false;
  if (prefersReducedMotion(view)) return false;
  if (nav?.connection?.saveData) return false;
  if (typeof nav?.deviceMemory === 'number' && nav.deviceMemory <= 1) return false;
  try {
    const probe = doc?.createElement?.('video');
    return Boolean(probe?.canPlayType?.('video/mp4; codecs="avc1.42E01E"'));
  } catch {
    return false;
  }
}

/** A photo list as this screen shows it: without the clips when it plays none. */
export function playable(photos, canPlay) {
  return canPlay ? photos : photos.filter((photo) => !photo?.video);
}

/** How long a clip holds the glass, in ms: its own length within the limits. */
export function clipMs(entry) {
  const seconds = Number(entry?.seconds);
  const length = seconds > 0 ? seconds : CLIP_MOST_SECONDS;
  return Math.round(Math.min(CLIP_MOST_SECONDS, Math.max(CLIP_LEAST_SECONDS, length)) * 1000);
}

/**
 * Play `entry`'s clip in `video` (muted, inline, once). `onDone` runs once:
 * when it ends, reaches the limit, or will not play; `played` says whether
 * any of it showed. Returns a stop function that unloads it (a decoder held
 * by a hidden clip is memory a Pi does not have).
 */
let plays = 0;

export function playClip(video, entry, onDone, { limitMs = clipMs(entry) + 1000 } = {}) {
  // Which play this is: a late stop of an earlier clip on the same element
  // (a quick "next, next") must not unload the one playing now.
  const mine = String(++plays);
  video.dataset.clip = mine;
  let done = false;
  let played = false;
  let guard = null;
  const finish = () => {
    if (done) return;
    done = true;
    clearTimeout(guard);
    onDone?.(played);
  };
  const onPlaying = () => { played = true; video.classList.add('is-playing'); };
  const onTime = () => { if (video.currentTime >= CLIP_MOST_SECONDS) finish(); };
  video.muted = true;
  video.defaultMuted = true;
  video.playsInline = true;
  video.loop = false;
  video.addEventListener('playing', onPlaying);
  video.addEventListener('timeupdate', onTime);
  video.addEventListener('ended', finish);
  video.addEventListener('error', finish);
  // A clip that stalls or never starts still gives way, a little after its length.
  guard = setTimeout(finish, limitMs + 8000);
  video.src = entry.video;
  try {
    const started = video.play?.();
    started?.catch?.(finish);
  } catch {
    finish();
  }
  return () => {
    done = true;
    clearTimeout(guard);
    video.removeEventListener('playing', onPlaying);
    video.removeEventListener('timeupdate', onTime);
    video.removeEventListener('ended', finish);
    video.removeEventListener('error', finish);
    if (video.dataset.clip !== mine) return;
    delete video.dataset.clip;
    video.classList.remove('is-playing');
    try {
      video.pause?.();
      video.removeAttribute('src');
      video.load?.();
    } catch {
      // jsdom has no media: nothing to unload.
    }
  };
}
