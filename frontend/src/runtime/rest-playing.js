/**
 * What a resting face says is playing (the ambient face's line, the photo
 * face's line under its clock): one dim line, the track, who by and where,
 * while something plays; nothing when nothing does, and nothing on a screen
 * whose Now Playing is switched off (#202, core/now-playing-pref.js).
 *
 * A resting screen has no controls on it by design (the first touch wakes the
 * panel and is swallowed), so this reports and offers nothing. Part of the
 * resting faces' own chunk (./rest-faces.js), not the start-up bundle.
 */

import { isolate } from '../core/format.js';
import { withoutIgnored } from '../core/ignored.js';
import { nowPlayingShown } from '../core/now-playing-pref.js';
import { chooseActive, liveProgressOf, whereText } from './nowplaying.js';

/**
 * @returns {{ text: string, progress: number } | null} `progress` is 0 to 1,
 *   or not finite where the player reports no position (a radio stream).
 */
export function restPlaying(states) {
  if (!nowPlayingShown()) return null;
  // The ignore list applies here as it does to the dock: filtered before the
  // pick, not after, or an ignored player (the car's) reaches the picker and
  // gets surfaced. `withoutIgnored` reads the cache `loadIgnored` filled;
  // before it answers it is a pass-through.
  const visible = withoutIgnored(states);
  // The dock's own picker, so the resting screen and the bar can never
  // disagree about which player the house is listening to. Playing only: a
  // paused speaker is not worth a line on a resting screen.
  const id = chooseActive(visible, { includePaused: false });
  const active = id ? visible[id] : null;
  const attributes = active?.attributes ?? {};
  const title = attributes.media_title ?? '';
  if (!title) return null;
  const artist = attributes.media_artist ?? attributes.media_series_title ?? '';
  return {
    text: [artist ? `${isolate(title)} — ${isolate(artist)}` : isolate(title), whereText(id, visible)].filter(Boolean).join(' · '),
    progress: liveProgressOf(active),
  };
}
