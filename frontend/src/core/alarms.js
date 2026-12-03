/**
 * The house's alarms, as the server keeps them (backend alarms service,
 * api/alarms.py): every alarm, the next time each one goes off, and which are
 * ringing now.
 *
 * A module-level cache modeled on core/cook.js, for the same reasons: the
 * bedside face, its Alarms sheet and the ringing view all read one state, and
 * every screen is pushed the same `alarms` body (runtime/boot-directives.js).
 * Whatever answered last — a push, or the reply to this screen's own tap — is
 * the state.
 *
 * Bodies carry a `revision` the server bumps on every change. A body with an
 * older revision than the one held is a reply that crossed a push on the way
 * and is dropped — unless it is also stamped later (`now`), which is a server
 * that restarted and began counting again, and that one is the truth.
 *
 * Times are epoch milliseconds on the server's clock. `now` in every body says
 * how far this screen's clock is from it, so a tablet whose clock is a minute
 * out still rings with the house.
 */

const listeners = new Set();

const EMPTY = Object.freeze({ alarms: [], upcoming: [], ringing: [], revision: -1, now: 0 });

let state = EMPTY;
/** Server clock minus this screen's, in milliseconds. */
let skew = 0;

/** Take an alarms body (a push, or a reply). Returns whether it was taken. */
export function setAlarms(body, nowMs = Date.now()) {
  if (!body || typeof body !== 'object') return false;
  const revision = Number.isFinite(Number(body.revision)) ? Number(body.revision) : 0;
  const stamp = Number(body.now) || 0;
  const restarted = revision < state.revision && stamp > state.now;
  const older = revision < state.revision || (revision === state.revision && stamp < state.now);
  if (older && !restarted) return false;
  state = {
    alarms: Array.isArray(body.alarms) ? body.alarms : [],
    upcoming: Array.isArray(body.upcoming) ? body.upcoming : [],
    ringing: Array.isArray(body.ringing) ? body.ringing : [],
    revision,
    now: stamp,
  };
  if (stamp) skew = stamp - nowMs;
  for (const listener of [...listeners]) {
    try {
      listener(state);
    } catch (error) {
      console.error('homeframe: alarms listener threw', error);
    }
  }
  return true;
}

export function getAlarms() {
  return state;
}

/** Called with the state on every change. Returns an unsubscribe. */
export function onAlarms(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The server's clock now, in epoch ms, from this screen's and the last body's skew. */
export function serverNow(nowMs = Date.now()) {
  return nowMs + skew;
}

/**
 * A server epoch-ms time on this screen's clock, for a Date to print. Whole
 * minutes only: a screen a minute out shows the alarm by its own clock, but
 * one a few seconds behind printed a 6:30 alarm as 6:29 (#86).
 */
export function localTime(atMs) {
  return Number(atMs) - Math.round(skew / 60_000) * 60_000;
}

export function alarmById(id, alarms = state) {
  return alarms.alarms.find((alarm) => alarm.id === id) ?? null;
}

/** Whether an alarm (or an upcoming/ringing entry) rings on `panelId`. */
export function ringsOn(entry, panelId) {
  if (!panelId) return false;
  return Array.isArray(entry?.panels) && entry.panels.map(String).includes(String(panelId));
}

/**
 * What is ringing on this panel right now, the earliest first: rings whose
 * panels include it and that are not snoozed (a snoozed ring is due again at
 * `snoozed_until`, which this answers for by the server's clock, so a ring
 * comes back on time even if the push that says so is late).
 */
export function ringingOn(panelId, alarms = state, nowMs = Date.now()) {
  const now = nowMs + skew;
  return alarms.ringing
    .filter((ring) => ringsOn(ring, panelId))
    .filter((ring) => !ring.snoozed_until || Number(ring.snoozed_until) <= now)
    .sort((a, b) => Number(a.occurrence_at) - Number(b.occurrence_at));
}

/** The next time an alarm goes off on this panel (after skips), or null. A viewer (no panel) sees the house's. */
export function nextUpcoming(panelId, alarms = state) {
  const list = alarms.upcoming
    .filter((entry) => !panelId || ringsOn(entry, panelId))
    .slice()
    .sort((a, b) => Number(a.at) - Number(b.at));
  return list[0] ?? null;
}

/**
 * When an alarm would next go off by its time and days alone, ignoring skips,
 * on this screen's local clock (the house's time zone: a bedside screen is in
 * the house). Used only to tell "Alarm skipped" from "No alarm"; the server's
 * `upcoming` is the authority on when anything rings.
 */
export function rawNextOccurrence(alarm, now = new Date()) {
  const [hh, mm] = String(alarm?.time ?? '').split(':').map(Number);
  if (!Number.isInteger(hh) || !Number.isInteger(mm)) return null;
  const days = Array.isArray(alarm.days) ? alarm.days : [];
  for (let offset = 0; offset < 8; offset += 1) {
    const at = new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset, hh, mm, 0, 0);
    if (at <= now) continue;
    // 0 = Monday in the contract; JS counts from Sunday.
    const weekday = (at.getDay() + 6) % 7;
    if (!days.length || days.includes(weekday)) return at;
  }
  return null;
}

/*
 * Snoozes taken on this screen that the server has not heard of yet (it was
 * away), `[{ id, until }]` with `until` on this screen's clock: the ringing
 * view keeps them (runtime/alarm-ring.js), the bedside face says "Snoozed
 * until 6:39" from them (#97). Kept apart from the server's state, which they
 * are not.
 */
let localSnoozes = [];
const localListeners = new Set();

/** Set this screen's own snoozes; listeners hear only a change. */
export function setLocalSnoozes(list) {
  const next = (Array.isArray(list) ? list : [])
    .filter((entry) => entry && entry.id && Number(entry.until) > 0)
    .map((entry) => ({ id: String(entry.id), until: Number(entry.until) }))
    .sort((a, b) => a.until - b.until);
  if (JSON.stringify(next) === JSON.stringify(localSnoozes)) return;
  localSnoozes = next;
  for (const listener of [...localListeners]) {
    try {
      listener(localSnoozes);
    } catch (error) {
      console.error('homeframe: snooze listener threw', error);
    }
  }
}

export function getLocalSnoozes() {
  return localSnoozes;
}

/** Called on every change to this screen's own snoozes. Returns an unsubscribe. */
export function onLocalSnoozes(listener) {
  localListeners.add(listener);
  return () => localListeners.delete(listener);
}

/** For the tests: forget everything. */
export function resetAlarms() {
  state = EMPTY;
  skew = 0;
  listeners.clear();
  localSnoozes = [];
  localListeners.clear();
}
