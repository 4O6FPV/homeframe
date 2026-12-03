/**
 * What a screen says when its profile refuses something (docs/PERMISSIONS.md):
 * the server's `reason`, in the screen's language. Calm words, not an error:
 * "Ask an adult" on a kid's screen, "Not available on this screen" elsewhere.
 */

import { t } from './i18n.js';

const WORDS = {
  ask_adult: () => t('access.ask_adult'),
  not_here: () => t('access.not_here'),
  media_time: () => t('access.media_time'),
  ended: () => t('access.ended'),
  guest_music: () => t('access.guest_music'),
};

/** The words for a refusal (`{code: 'not_permitted', reason}`), else null. */
export function refusalWords(said) {
  if (said?.code !== 'not_permitted') return null;
  // Only our own reasons: a name like "constructor" must not reach Object's methods.
  return Object.hasOwn(WORDS, said.reason) ? WORDS[said.reason]() : null;
}
