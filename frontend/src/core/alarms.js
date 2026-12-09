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

const EMPTY = Object.freeze({ alarms: [], upcoming: [], ringing: [], revision: -1, now: 0, zone: '', covered_ms: 0 });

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
    // The house's zone and how far `upcoming` is the server's word (#187).
    zone: typeof body.zone === 'string' ? body.zone : '',
    covered_ms: Number(body.covered_ms) || 0,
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

/** How long after an occurrence's time the server's word is waited for before this screen rings it itself. */
export const LOCAL_RING_GRACE_MS = 20_000;
/** A ring this screen started itself ends here, as the server's does (alarms/service.py RING_TIMEOUT_MS). */
export const LOCAL_RING_WINDOW_MS = 30 * 60_000;

/** The server's word on an alarm's rings reaches this far past its body when none is said (alarms/agent_view.py HORIZON_MS). */
const COVERED_MS = 48 * 3_600_000;
const DAY_MS = 86_400_000;

/**
 * Rings from the alarms' own rules (#187), for the ones `upcoming` cannot
 * name: it holds only each alarm's next ring, so a server away for days left
 * a daily alarm silent after the first. Past the next ring, or past
 * `covered_ms` after the body when the server named none (away, skipped), an
 * alarm that repeats rings by its `time` and `days` in the house's zone
 * (`zone`; this screen's own when none is said). Only the dates a ring still
 * due could be on are worked out. A one-off has no pattern: `upcoming` is all
 * it has.
 */
function ruleRings(panelId, alarms, now) {
  const { wall, instant } = zoneClock(alarms.zone);
  const covered = coveredUntil(alarms);
  // The zone's dates half an hour ago and now: all a ring still sounding can be on.
  const dates = new Set([now - LOCAL_RING_WINDOW_MS, now].map((t) => Math.floor(wall(t) / DAY_MS)));
  const out = [];
  for (const alarm of alarms.alarms) {
    const minutes = ruleMinutes(alarm, panelId);
    if (minutes === null) continue;
    const first = alarms.upcoming.find((entry) => entry.alarm_id === alarm.id);
    const from = first ? Number(first.at) : covered;
    for (const day of dates) {
      if (!alarm.days.includes((new Date(day * DAY_MS).getUTCDay() + 6) % 7)) continue;
      const real = instant(day * DAY_MS + minutes * 60_000);
      if (real <= from) continue;
      out.push({ alarm_id: alarm.id, at: real, panels: alarm.panels, sound: soundAt(alarm, real) });
    }
  }
  return out;
}

/** The house's wall clock (`zone`; this screen's own when none is said, or one it does not know). */
function zoneClock(zone) {
  const options = { hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric' };
  let parts;
  try {
    parts = new Intl.DateTimeFormat('en-US', { timeZone: zone || undefined, ...options });
  } catch {
    parts = new Intl.DateTimeFormat('en-US', options);
  }
  // The zone's wall clock at an instant, as if it were UTC.
  const wall = (t) => {
    const p = {};
    for (const { type, value } of parts.formatToParts(t)) p[type] = Number(value);
    return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute);
  };
  const off = (t) => wall(t) - (t - (t % 60_000));
  // The instant whose zone clock reads `local`; in a spring-forward gap, the one past the jump.
  const instant = (local) => {
    const guess = local - off(local);
    const again = local - off(guess);
    return wall(again) === local ? again : guess;
  };
  return { wall, instant };
}

/** Until when `upcoming` is the server's whole word on an alarm it named no ring for. */
function coveredUntil(alarms) {
  return (Number(alarms.now) || 0) + (alarms.covered_ms || COVERED_MS);
}

/** A repeating alarm's time as minutes past midnight, when it is on and rings on `panelId`; else null. */
function ruleMinutes(alarm, panelId) {
  const [hh, mm] = String(alarm.time).split(':').map(Number);
  if (!alarm.enabled || !alarm.days?.length || !ringsOn(alarm, panelId) || !(hh >= 0 && mm >= 0)) return null;
  return hh * 60 + mm;
}

/** The sound of the ring at `at`: an alarm with several takes them a day each. */
function soundAt(alarm, at) {
  const sounds = alarm.sounds ?? [];
  return sounds.length ? sounds[Math.floor(at / DAY_MS) % sounds.length] : alarm.sound;
}

/**
 * The next ring on this panel after now, for the line that names it (the
 * bedside's "Alarm 6:30 AM"): `{ alarm_id, at }`, or null. While the server
 * is heard this is `upcoming`'s first, as before. Once the ring it named has
 * passed with no newer word, or `covered_ms` has run out on an alarm it named
 * none for, a repeating alarm's next ring is worked out from its rule, as the
 * ring itself is (`ruleRings`, #187): the line used to keep naming a morning
 * that had gone, then nothing, on a screen that went on ringing (#217).
 */
export function nextRing(panelId, alarms = state, nowMs = Date.now()) {
  if (!panelId) return nextUpcoming(panelId, alarms);
  const now = nowMs + skew;
  const named = alarms.upcoming.filter((entry) => ringsOn(entry, panelId));
  const found = named.filter((entry) => Number(entry.at) > now).map((entry) => ({ alarm_id: entry.alarm_id, at: Number(entry.at) }));
  const covered = coveredUntil(alarms);
  let clock = null;
  for (const alarm of alarms.alarms) {
    const minutes = ruleMinutes(alarm, panelId);
    if (minutes === null) continue;
    const first = alarms.upcoming.find((entry) => entry.alarm_id === alarm.id);
    // Named and still to come: the server's word. Not named: its word until `covered`.
    if (first ? Number(first.at) > now : now <= covered) continue;
    clock ??= zoneClock(alarms.zone);
    const today = Math.floor(clock.wall(now) / DAY_MS);
    for (let day = today; day <= today + 7; day += 1) {
      if (!alarm.days.includes((new Date(day * DAY_MS).getUTCDay() + 6) % 7)) continue;
      const at = clock.instant(day * DAY_MS + minutes * 60_000);
      if (at <= now) continue;
      found.push({ alarm_id: alarm.id, at });
      break;
    }
  }
  if (!found.length) {
    // Nothing to come that this screen can work out: a one-off whose time has
    // passed unanswered stays named, as it always was.
    return named.length ? nextUpcoming(panelId, alarms) : null;
  }
  return found.sort((a, b) => a.at - b.at)[0];
}

/**
 * Occurrences this screen rings on its own because the server has not said a
 * word since they came due (#134): it is away, or the network is. The server
 * rings an alarm by its clock and pushes the state; a screen that cannot hear
 * it never got the push, and a wall or a Pi with the server down at 6:30
 * stayed silent while the tablet's app rang. Only the occurrences the last
 * body named as next (`upcoming`, after skips), only when that body was
 * stamped before them (`now`: any later body is the server's answer, ringing
 * or skipped), only after LOCAL_RING_GRACE_MS (a push on its way lands first)
 * and only within LOCAL_RING_WINDOW_MS. Shaped as the server's ring records,
 * with `local: true`; a press on one is sent like any other when the server
 * is back (runtime/alarm-ring.js), and the server's state replaces it.
 *
 * An alarm that repeats rings past its next ring from its rule too, however
 * long the server is away (`ruleRings`, #187).
 *
 * `resumed` is `Map<alarm_id, ms>` of the snoozes this screen took that have
 * run out (on this screen's clock): the server counts a ring's 30 minutes from
 * when it rang again, so a snooze that ends more than 30 minutes after the
 * occurrence rings, and gets its own window from there (#151).
 */
export function localRings(panelId, alarms = state, nowMs = Date.now(), resumed = null) {
  if (!panelId) return [];
  const now = nowMs + skew;
  const stamp = Number(alarms.now) || 0;
  const held = new Set(alarms.ringing.map((ring) => ring.alarm_id));
  return [...alarms.upcoming.filter((entry) => ringsOn(entry, panelId)), ...ruleRings(panelId, alarms, now)]
    .filter((entry) => !held.has(entry.alarm_id))
    .filter((entry) => {
      const at = Number(entry.at);
      if (!Number.isFinite(at) || at <= stamp || now - at < LOCAL_RING_GRACE_MS) return false;
      // A snooze that ran out after this occurrence is what is ringing; one before it is a day gone.
      const again = resumed?.get(entry.alarm_id);
      return again && again + skew >= at ? nowMs - again < LOCAL_RING_WINDOW_MS : now - at < LOCAL_RING_WINDOW_MS;
    })
    .map((entry) => ({
      alarm_id: entry.alarm_id,
      occurrence_at: Number(entry.at),
      since: Number(entry.at),
      snoozed_until: null,
      panels: entry.panels,
      sound: entry.sound,
      local: true,
    }))
    .sort((a, b) => a.occurrence_at - b.occurrence_at);
}

/**
 * The last body and the clock skew, for a page loaded again with the server
 * away (runtime/alarm-ring.js keeps them): taken only when nothing newer is
 * held, and the skew with it, since the body's `now` is from before the load.
 */
export function restoreAlarms(body, savedSkew = 0) {
  if (state.revision !== -1 || !body || typeof body !== 'object') return false;
  // A ring the body held has ended on the server by now unless it is recent:
  // the server times a ring out after LOCAL_RING_WINDOW_MS, and a kept ring
  // would otherwise sound until the server is back.
  const now = Date.now() + (Number(savedSkew) || 0);
  const ringing = (Array.isArray(body.ringing) ? body.ringing : []).filter((ring) => {
    const snoozed = Number(ring?.snoozed_until) || 0;
    return now - (snoozed || Number(ring?.since) || 0) < LOCAL_RING_WINDOW_MS;
  });
  const taken = setAlarms({ ...body, ringing });
  if (taken) skew = Number(savedSkew) || 0;
  return taken;
}

/** Server clock minus this screen's, as the last body said (kept with it, restoreAlarms). */
export function alarmSkew() {
  return skew;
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
