/**
 * The intercom's words (i18n/<tag>/intercom.json) and the lines made of them,
 * for the two parts that say them: the call's card and bar
 * (runtime/intercom.js) and the Intercom sheet (pages/window-intercom.js).
 * Each is an on-demand chunk; whichever arrives first brings the words.
 *
 * Not in screens.json, which every screen loads at start (NFR-2): the few
 * words the menu needs before a call (its entry, the missed count) stay there.
 */

import { isolate } from '../core/format.js';
import { hasMessage, loadCatalogs, registerCatalog, registerCatalogLoaders, t } from '../core/i18n.js';
import { isMissed } from '../core/intercom.js';
import words from '../i18n/en/intercom.json';

registerCatalog('en', words);
registerCatalogLoaders(import.meta.glob(['../i18n/*/intercom.json', '!../i18n/en/**'], { import: 'default' }));

/** The words of the language this screen speaks, fetched once (English is here already). */
export function intercomWords() {
  return loadCatalogs().catch(() => {});
}

/** An ended call's reason, as the caller reads it. */
const ENDED = {
  declined: 'intercom.ended.declined',
  no_answer: 'intercom.ended.noAnswer',
  hung_up: 'intercom.ended.hungUp',
  time_up: 'intercom.ended.timeUp',
  dropped: 'intercom.ended.dropped',
  cancelled: 'intercom.ended.notSent',
  delivered: 'intercom.ended.delivered',
  failed: 'intercom.ended.failed',
  message: 'intercom.ended.message',
};

/** One line for the bar or the note: what is happening, from this end. Pure. */
export function callLine(call, now = Date.now()) {
  if (!call) return '';
  // A room's name inside the line (core/format.js isolate).
  const name = isolate(call.peer?.name ?? t('intercom.line.someone'));
  switch (call.state) {
    case 'ringing':
      if (call.role === 'caller') return t('intercom.line.calling', { name });
      return t(call.urgent ? 'intercom.line.ringingUrgent' : 'intercom.line.ringing', { name });
    case 'live': {
      const since = call.answered_ms ?? call.started_ms ?? now;
      const seconds = Math.max(0, Math.floor((now - since) / 1000));
      const clock = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
      return t(call.auto && call.role === 'callee' ? 'intercom.line.listening' : 'intercom.line.live', { name, clock });
    }
    case 'recording':
      return t('intercom.line.recording', { name });
    case 'sending':
      return t('intercom.line.sending', { name });
    case 'waiting':
      return t('intercom.line.waiting', { name });
    case 'ended':
      if (call.reply) return t('intercom.line.reply', { name, reply: isolate(call.reply) });
      // Turned down here: not "Bedroom said not now" on the screen that said it.
      if (call.reason === 'declined' && call.role === 'callee') return t('intercom.ended.declinedHere');
      // Several screens rang and another one took it: it stops here, quietly.
      if (call.reason === 'answered_elsewhere') return t('intercom.ended.elsewhere');
      // Rang out here, or the caller gave up: a missed call on this screen.
      if (call.role === 'callee' && isMissed(call)) return t('intercom.ended.missed', { name });
      if (call.reason === 'withdrawn') return t('intercom.ended.withdrawn');
      return t(ENDED[call.reason] ?? 'intercom.ended.hungUp', { name });
    default:
      return '';
  }
}

/** A refusal's code (backend intercom/calls.py IntercomError), as its words. */
const REFUSED = {
  busy: 'intercom.refused.busy',
  caller_busy: 'intercom.refused.callerBusy',
  away: 'intercom.refused.away',
  unplaced: 'intercom.refused.unplaced',
  not_permitted: 'intercom.refused.notPermitted',
  answered_elsewhere: 'intercom.ended.elsewhere',
};

/**
 * Why a call did not go through, in this screen's language: the server's
 * code and the name it is about; the server's own words for a code this page
 * does not know. With `notified`, that their phone got a missed call. Pure.
 */
export function refusalLine(error) {
  const detail = error?.detail && typeof error.detail === 'object' ? error.detail : { code: error?.code };
  const name = detail.name ? isolate(detail.name) : '';
  let id = REFUSED[detail.code];
  if (detail.code === 'asleep') id = name ? 'intercom.refused.asleep' : 'intercom.refused.everyoneAsleep';
  if (detail.code === 'nobody') id = name ? 'intercom.refused.nobodyWhere' : 'intercom.refused.nobody';
  if (id && !name && /\{name\}/.test(words[id] ?? '')) id = null;
  const said = id && hasMessage(id) ? t(id, { name }) : (detail.error ?? error?.message ?? t('intercom.error.generic'));
  if (!detail.notified) return said;
  return t('intercom.refused.notified', { reason: said.replace(/\.$/, '') });
}

/**
 * The call is sound only because the app was refused the camera, in the
 * device's own words: an iPhone's or iPad's Settings (the iOS app says which,
 * `device` in its camera event), else the Android tablet app's.
 */
export function deniedWords(device) {
  if (device === 'iphone') return t('intercom.video.denied.iphone');
  if (device === 'ipad') return t('intercom.video.denied.ipad');
  return t('intercom.video.denied');
}
