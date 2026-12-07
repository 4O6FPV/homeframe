/**
 * The voice satellite on the glass (the tablet app's `homeframe-voice` events,
 * docs/TABLET-APP.md "Voice satellite"): the edge light while it listens, thinks
 * and replies, and a pill with the words heard and then the answer, both in the
 * shared presence layer (runtime/presence.js) so they keep off the face's
 * clock, header and tiles. Gone again at idle. Under an alarm ringing.
 *
 * On a Kid or Guest tablet (docs/PERMISSIONS.md "Voice", #68) the events carry
 * `scope` (kid or guest) and the pill wears a small tag saying the voice is
 * limited, so nobody wonders why the house's assistant says no. Only on the
 * pill: a room's screen never gets a banner about it.
 *
 * `window.__hfVoice` holds the last state, so a page that loads mid-run shows
 * it at once. On a screen with no voice satellite nothing ever arrives and
 * nothing is drawn.
 */

import { NAME, el, setText } from '../core/dom.js';
import { t } from '../core/i18n.js';

export const VOICE_EVENT = 'homeframe-voice';

const WORDS = {
  listening: 'Listening…',
  thinking: 'Thinking…',
  // A reply shows its words; an announcement comes with none.
  replying: '',
  error: 'Sorry, that didn\'t work',
};
/** The tag a limited voice wears, by `scope` (catalog ids, i18n/en/screens.json). */
const SCOPES = { kid: 'voice.scope.kid', guest: 'voice.scope.guest' };
/** An error is said, then the pill goes, as idle would. */
const ERROR_MS = 4000;

export function createVoiceIndicator({ host = document.body, win = window, presence = null } = {}) {
  const label = el('span', { class: 'hd-voice__label' });
  const words = el('span', { class: 'hd-voice__words', attrs: { ...NAME } }); // what was said, any script
  const tag = el('span', { class: 'hd-voice__scope' });
  const pill = el('div', {
    class: 'hd-voice',
    attrs: { role: 'status', 'aria-live': 'polite' },
    children: [el('span', { class: 'hd-voice__dot', attrs: { 'aria-hidden': 'true' } }), label, words, tag],
  });
  pill.hidden = true;
  if (presence) presence.add(pill, 20);
  else host.appendChild(pill);
  let errorTimer = null;
  const done = (state) => {
    presence?.setLight('voice', state);
    presence?.update();
  };

  function show(detail) {
    const state = String(detail?.state || 'idle');
    clearTimeout(errorTimer);
    if (!(state in WORDS)) {
      pill.hidden = true;
      pill.dataset.state = 'idle';
      done('idle');
      return;
    }
    pill.dataset.state = state;
    setText(label, WORDS[state]);
    // The words heard while it thinks, its answer while it replies.
    const text = typeof detail?.text === 'string' ? detail.text.trim() : '';
    setText(words, state === 'thinking' || state === 'replying' ? text : '');
    if (state === 'replying' && !text) setText(label, 'Speaking…');
    // An error the satellite words itself ("Sorry, I didn't catch that") says that instead.
    if (state === 'error' && text) setText(label, text);
    const scope = SCOPES[detail?.scope];
    setText(tag, scope ? t(scope) : '');
    pill.hidden = false;
    done(state);
    if (state === 'error') errorTimer = setTimeout(() => show({ state: 'idle' }), ERROR_MS);
  }

  const onEvent = (event) => show(event?.detail);
  win.addEventListener(VOICE_EVENT, onEvent);
  if (win.__hfVoice) show(win.__hfVoice);

  return {
    root: pill,
    show,
    destroy() {
      clearTimeout(errorTimer);
      win.removeEventListener(VOICE_EVENT, onEvent);
      pill.remove();
      done('idle');
    },
  };
}
