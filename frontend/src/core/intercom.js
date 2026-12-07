/**
 * The intercom as this screen knows it (backend intercom/calls.py): whether it
 * can call at all, and its call now. A call arrives as an `intercom` directive
 * on every change (runtime/boot-directives.js) and as the answer to every
 * press, so whatever came last is the state. The tablet app does a tablet's
 * audio; the page draws (runtime/intercom.js).
 */

import { isolate } from './format.js';
import { t } from './i18n.js';

const listeners = new Set();
let state = { canCall: false, canAnswer: true, audio: 'native', call: null, missed: [] };

function emit() {
  listeners.forEach((fn) => fn(state));
}

/** A call view from the server; an ended one replaces the live one it ends. */
export function setIntercomCall(call) {
  if (!call || typeof call !== 'object' || !call.id) return;
  if (state.call && state.call.id !== call.id && call.state === 'ended' && isActive(state.call)) return;
  state = { ...state, call };
  emit();
}

/** What `GET /api/intercom` said: who may call, how, and any call in flight. */
export function setIntercomOverview(body) {
  if (!body || typeof body !== 'object') return;
  const calls = Array.isArray(body.calls) ? body.calls : [];
  const live = calls.find(isActive) ?? null;
  state = { ...state, canCall: Boolean(body.can_call), audio: body.audio === 'browser' ? 'browser' : 'native',
            canAnswer: body.can_answer !== false,
            // The calls this screen did not get: unanswered, given up, or not rung in quiet hours.
            missed: Array.isArray(body.missed) ? body.missed : [],
            ...(live ? { call: live } : {}) };
  emit();
}

/** The missed calls, after the sheet cleared them or called one back. */
export function setIntercomMissed(missed) {
  state = { ...state, missed: Array.isArray(missed) ? missed : [] };
  emit();
}

export function clearIntercomCall() {
  state = { ...state, call: null };
  emit();
}

export function getIntercom() {
  return state;
}

export function onIntercom(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function isActive(call) {
  return Boolean(call) && ['ringing', 'live', 'recording', 'sending', 'waiting'].includes(call.state);
}

/** An ended call nobody took: it rang out, or the caller gave up first. */
export function isMissed(call) {
  return call?.state === 'ended' && ['no_answer', 'withdrawn'].includes(call.reason);
}

const ENDED = {
  declined: (name) => `${name} said not now`,
  no_answer: (name) => `${name} didn't answer`,
  hung_up: () => 'Call ended',
  time_up: () => 'Call ended after 10 minutes',
  dropped: () => 'The call dropped',
  cancelled: () => 'Message not sent',
  delivered: (name) => `Message played in ${name}`,
  failed: (name) => `${name} didn't take the message`,
};

/** One line for the bar or the note: what is happening, from this end. Pure. */
export function callLine(call, now = Date.now()) {
  if (!call) return '';
  // A room's name inside an English line (core/format.js isolate).
  const name = isolate(call.peer?.name ?? 'Someone');
  const urgent = call.urgent ? ' (urgent)' : '';
  switch (call.state) {
    case 'ringing':
      return call.role === 'caller' ? `Calling ${name}…` : `${name} is calling${urgent}`;
    case 'live': {
      const since = call.answered_ms ?? call.started_ms ?? now;
      const seconds = Math.max(0, Math.floor((now - since) / 1000));
      const clock = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
      if (call.auto && call.role === 'callee') return `Intercom: ${name} is listening · ${clock}`;
      return `On a call with ${name} · ${clock}`;
    }
    case 'recording':
      return `Speak your message for ${name}`;
    case 'sending':
      return `Sending to ${name}…`;
    case 'waiting':
      return `Message sent to ${name}. Waiting for a reply`;
    case 'ended':
      if (call.reply) return `${name}: ${isolate(call.reply)}`;
      // Turned down here: not "Bedroom said not now" on the screen that said it.
      if (call.reason === 'declined' && call.role === 'callee') return 'Call declined';
      // Several screens rang and another one took it: it stops here, quietly.
      if (call.reason === 'answered_elsewhere') return t('intercom.ended.elsewhere');
      // Rang out here, or the caller gave up: a missed call on this screen.
      if (call.role === 'callee' && isMissed(call)) return t('intercom.ended.missed', { name });
      if (call.reason === 'withdrawn') return t('intercom.ended.withdrawn');
      return (ENDED[call.reason] ?? (() => 'Call ended'))(name);
    default:
      return '';
  }
}
