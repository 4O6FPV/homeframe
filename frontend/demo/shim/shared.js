/**
 * What the demo's frames share (docs/DEMO.md, "In-browser demo").
 *
 * Each screen and the admin on the landing page is its own frame with its own
 * stand-in server (server.js). What one of them changes that another must see
 * (a board the visitor built in the admin, a screen waiting with a pairing
 * code, how far the setup guide got) is kept here: in the tab's
 * sessionStorage, so it lasts as long as the tab and never leaves it, and told
 * to the other frames and the landing page on a BroadcastChannel.
 */

const PREFIX = 'homeframe-demo-shared.';
const CHANNEL = 'homeframe-demo';

let channel = null;
try {
  channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel(CHANNEL) : null;
} catch {
  channel = null;
}

const memory = new Map();

/** The value kept under `key`, or `fallback`. */
export function read(key, fallback = null) {
  try {
    const raw = sessionStorage.getItem(PREFIX + key);
    // Storage answers: what it holds is the truth, even "nothing" (another frame forgot it).
    return raw !== null ? JSON.parse(raw) : fallback;
  } catch {
    // Storage refused (a private window): the page's own memory.
    return memory.has(key) ? JSON.parse(memory.get(key)) : fallback;
  }
}

/** Keep `value` under `key` and tell the other frames (`null` forgets it). */
export function write(key, value, { quiet = false } = {}) {
  const text = JSON.stringify(value);
  try {
    if (value === null) sessionStorage.removeItem(PREFIX + key);
    else sessionStorage.setItem(PREFIX + key, text);
  } catch {
    // Memory only.
  }
  if (value === null) memory.delete(key);
  else memory.set(key, text);
  if (!quiet) tell({ kind: 'changed', key });
}

/** Say something to every other frame of this tab (and the landing page). */
export function tell(message) {
  try {
    channel?.postMessage(message);
  } catch {
    // Nobody listening.
  }
}

/** Hear what the other frames say. Returns a function that stops listening. */
export function hear(fn) {
  if (!channel) return () => {};
  const on = (event) => fn(event.data ?? {});
  channel.addEventListener('message', on);
  return () => channel.removeEventListener('message', on);
}

/** Forget everything shared (the landing page's "Reset the house"). */
export function forgetAll() {
  try {
    for (const key of Object.keys(sessionStorage)) if (key.startsWith(PREFIX)) sessionStorage.removeItem(key);
  } catch {
    // Nothing kept.
  }
  memory.clear();
  tell({ kind: 'reset' });
}
