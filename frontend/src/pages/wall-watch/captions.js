/**
 * Captions for a YouTube video on the wall's player (#265): on or off, and
 * remembered on this screen.
 *
 * They are YouTube's own. The embedded player is asked with its own
 * parameters (`cc_load_policy`, `cc_lang_pref`) when a video opens and its
 * own captions module while one plays (pages/wall-watch/player.js); nothing
 * here reads, fetches or draws a caption, and a video that has none shows
 * none.
 *
 * The choice is this screen's and nobody else's, so it is kept in this
 * screen's own storage (as the voice search's room is, core/voice-search.js):
 * somebody hard of hearing in the kitchen turns them on once there, and the
 * bedroom's screen is not changed by it. A screen whose storage was cleared
 * starts with them off again.
 */

import { getLocale } from '../../core/i18n.js';

export const CAPTIONS_KEY = 'hf.watch.captions';

/** Whether this screen last had captions on. Off where nothing is remembered. */
export function captionsRemembered(storage = undefined) {
  try {
    return (storage ?? globalThis.localStorage)?.getItem(CAPTIONS_KEY) === '1';
  } catch {
    return false;
  }
}

export function rememberCaptions(on, storage = undefined) {
  try {
    const store = storage ?? globalThis.localStorage;
    if (on) store?.setItem(CAPTIONS_KEY, '1');
    else store?.removeItem(CAPTIONS_KEY);
  } catch {
    // Storage that cannot be written: the choice lasts for this video.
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
