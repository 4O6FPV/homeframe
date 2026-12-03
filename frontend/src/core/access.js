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
};

/** The words for a refusal (`{code: 'not_permitted', reason}`), else null. */
export function refusalWords(said) {
  return said?.code === 'not_permitted' ? WORDS[said.reason]?.() ?? null : null;
}
