/**
 * The intercom as this screen knows it (backend intercom/calls.py): whether it
 * can call at all, and its call now. A call arrives as an `intercom` directive
 * on every change (runtime/boot-directives.js) and as the answer to every
 * press, so whatever came last is the state. The tablet app does a tablet's
 * audio; the page draws (runtime/intercom.js). The lines a call is said with
 * are with the intercom's words (runtime/intercom-words.js), loaded on demand.
 */

const listeners = new Set();
let state = { canCall: false, canAnswer: true, audio: 'native', call: null, missed: [] };

function emit() {
  listeners.forEach((fn) => fn(state));
}

/** A call view from the server; an ended one replaces the live one it ends. */
export function setIntercomCall(call) {
  if (!call || typeof call !== 'object' || !call.id) return;
  if (state.call && state.call.id !== call.id && call.state === 'ended' && isActive(state.call)) return;
  // The call says who does this end's audio (a wall whose intercom was just
  // turned on): newer than what the last overview said.
  const audio = call.audio === 'browser' || call.audio === 'native' ? call.audio : state.audio;
  state = { ...state, call, audio };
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
