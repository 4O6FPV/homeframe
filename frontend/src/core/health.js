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
  for (const listener of listeners) listener(connected);
  return true;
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
  listeners.clear();
}
