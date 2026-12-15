/**
 * Captions for a YouTube video on the wall's player (#265): on or off, and
 * kept for this screen by the server (#240).
 *
 * They are YouTube's own. The embedded player is asked with its own
 * parameters (`cc_load_policy`, `cc_lang_pref`) when a video opens and its
 * own captions module while one plays (pages/wall-watch/player.js); nothing
 * here reads, fetches or draws a caption, and a video that has none shows
 * none.
 *
 * The choice is this screen's and nobody else's: somebody hard of hearing in
 * the kitchen turns them on once there, and the bedroom's screen is not
 * changed by it. It is kept on the screen's record on the server (backend
 * media/wallwatch.py `set_youtube_captions`, the hello's
 * `watch.youtube_captions`), as the screen's starting volume is, so a
 * browser whose storage was cleared, or a screen set up again, keeps it.
 * A screen that remembered it in its own storage before (`CAPTIONS_KEY`)
 * starts with them on, and that choice moves to the server the first time.
 */

import { getLocale } from '../../core/i18n.js';

/** Where a screen kept the choice before the server did: read, then cleared. */
export const CAPTIONS_KEY = 'hf.watch.captions';

function heldHere(storage) {
  try {
    return (storage ?? globalThis.localStorage)?.getItem(CAPTIONS_KEY) === '1';
  } catch {
    return false;
  }
}

/**
 * Whether this screen has captions on: the server's word (`kept`), or an
 * older choice still in this screen's storage. Off where neither says so.
 */
export function captionsRemembered(kept = false, storage = undefined) {
  return kept === true || heldHere(storage);
}

/**
 * Keep the choice: sent to the server (`save`, the screen's own request),
 * and the older copy in this screen's storage dropped. A send that fails
 * leaves the choice for this video, and the server's for the next.
 */
export function rememberCaptions(on, { save = null, storage = undefined } = {}) {
  try {
    (storage ?? globalThis.localStorage)?.removeItem(CAPTIONS_KEY);
  } catch {
    // Storage that cannot be written: nothing was kept there either.
  }
  try {
    Promise.resolve(save?.(Boolean(on))).catch(() => {});
  } catch {
    // A save that throws at once is one that failed.
  }
}

/**
 * The language captions are asked for in: the screen's own ("en-US" is
 * "en"), as YouTube's `cc_lang_pref` takes it. '' where it is not a plain
 * language code, and YouTube then chooses.
 */
export function captionLanguage(tag = getLocale()) {
  const primary = String(tag ?? '').split('-')[0].toLowerCase();
  return /^[a-z]{2,3}$/.test(primary) ? primary : '';
}
