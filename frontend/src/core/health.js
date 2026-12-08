/**
 * Whether the house is actually answering — the fact the panel cannot see.
 *
 * A panel has two connections and only ever knew about one of them. Its socket
 * to *us* is what `connection.js` reports, and that socket is perfectly healthy
 * during the outage that matters most: Home Assistant goes down, the backend
 * stays up, and every tile on every wall keeps its last value forever. Nothing
 * moves, nothing errors, nothing on the glass says the numbers are from before
 * dinner. It looks exactly like a quiet house.
 *
 * The server knows — it holds the Home Assistant socket — so it says so, on
 * both edges, and this is where the panel keeps the answer. A module-level
 * store rather than context, for the same reason `core/alerts.js` is one: the
 * status strip has to hear about it the moment it changes, and it arrives on
 * its own message rather than inside a state batch. A house that has stopped
 * answering produces no state batches at all, which is the whole problem.
 *
 * Starts `true`. An unstarted panel has no evidence of an outage, and a strip
 * that announced one during the second before its first message would be
 * crying wolf on every boot.
 */

let connected = true;
/** Whether anything has actually told us. Distinct from "told us yes". */
let known = false;
const listeners = new Set();

/**
 * How long Home Assistant must have been silent before a screen says so: a
 * restart of Home Assistant takes a few seconds, and a notice (or a board of
 * grayed controls) for each one would be noise. One number for the pill
 * (runtime/boot-status.js) and for the controls (`haAway`), so they change
 * together.
 */
export const HOUSE_AFTER_MS = 20 * 1000;

/* "Away" is "not connected" that has lasted HOUSE_AFTER_MS. Not a second
 * detector: the same report from the server, held back by the same grace the
 * pill has, so a blip grays nothing. Back is at once. */
let away = false;
let awayTimer = null;
/* When it went away, kept for the page's own reload (#151): the server only
 * says "not answering now", so a page reloaded in the middle of an outage
 * would otherwise start the wait again and name the reload as the start. The
 * session's own storage: it survives a reload, not a closed tab. */
const DOWN_KEY = 'hadash.ha.down';
let downSince = null;

function storage() {
  try {
    return typeof sessionStorage === 'undefined' ? null : sessionStorage;
  } catch {
    return null;
  }
}

function rememberedDown() {
  const raw = Number(storage()?.getItem(DOWN_KEY));
  return Number.isFinite(raw) && raw > 0 && raw <= Date.now() ? raw : null;
}

function noteDown(first) {
  downSince = (first ? rememberedDown() : null) ?? Date.now();
  try {
    storage()?.setItem(DOWN_KEY, String(downSince));
  } catch { /* a full or blocked store: the wait just starts again after a reload */ }
}

function noteUp() {
  downSince = null;
  try {
    storage()?.removeItem(DOWN_KEY);
  } catch { /* as above */ }
}

/** When Home Assistant stopped answering (epoch ms), or null while it does. */
export function haDownSince() {
  return connected ? null : downSince;
}
const awayListeners = new Set();

function setAway(value) {
  clearTimeout(awayTimer);
  awayTimer = null;
  if (away === value) return;
  away = value;
  for (const listener of [...awayListeners]) listener(away);
}

/** Whether Home Assistant is reachable, as last reported by the server. */
export function haConnected() {
  return connected;
}

/**
 * Record what the server said.
 *
 * Listeners fire only on a *change*, so the strip rebuilds when the house drops
 * and when it comes back, and not on every hello that repeats what it already
 * knew. Returns whether anything changed, which is what lets a caller skip work.
 */
export function setHaConnected(value) {
  const next = Boolean(value);
  const first = !known;
  known = true;
  if (!first && next === connected) return false;
  connected = next;
  if (first && next) return false;
  if (connected) {
    noteUp();
    setAway(false);
  } else {
    noteDown(first);
    if (!away && awayTimer === null) {
      const left = HOUSE_AFTER_MS - (Date.now() - downSince);
      if (left <= 0) setAway(true);
      else awayTimer = setTimeout(() => setAway(true), left);
    }
  }
  for (const listener of listeners) listener(connected);
  return true;
}

/**
 * Whether Home Assistant has been unreachable long enough to say so: what a
 * control that needs it shows before anybody presses it (#151).
 */
export function haAway() {
  return away;
}

/** Told when `haAway()` changes. Returns its own unsubscribe. */
export function onHaAway(listener) {
  awayListeners.add(listener);
  return () => awayListeners.delete(listener);
}

/**
 * The entities Homeframe answers for itself, with or without Home Assistant:
 * its own calendars, lists and weather. The server's list, mirrored
 * (backend/homeframe/ha/local.py `is_local`).
 */
const LOCAL_PREFIXES = ['calendar.homeframe_', 'todo.homeframe_'];
const LOCAL_WEATHER = 'weather.homeframe';

export function isLocalEntity(id) {
  return typeof id === 'string' && (id === LOCAL_WEATHER || LOCAL_PREFIXES.some((prefix) => id.startsWith(prefix)));
}

/**
 * Whether anything in a list of entity ids is Home Assistant's: the one test
 * for "this control needs Home Assistant". No ids, or only Homeframe's own,
 * means it does not.
 */
export function needsHouse(ids) {
  return [].concat(ids ?? []).some((id) => typeof id === 'string' && id !== '' && !isLocalEntity(id));
}

/** Told when the answer changes. Returns its own unsubscribe. */
export function onHaConnected(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Tests only — a fresh module between cases. */
export function _resetHealth() {
  connected = true;
  known = false;
  downSince = null;
  listeners.clear();
  clearTimeout(awayTimer);
  awayTimer = null;
  away = false;
  awayListeners.clear();
}
