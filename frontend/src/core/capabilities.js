/**
 * What this screen may attempt, by name (backend models/tiers.py).
 *
 * The server sends one table with the hello; this holds it so a feature asks
 * `can('onscreen_video')` instead of comparing tiers. A tier is how a screen
 * looks; a capability is what it may do, and the top rung (`max`) differs from
 * `high` only in these.
 *
 * Nothing known is nothing allowed: before the hello, and on a server older
 * than a capability, `can()` is false.
 */

let current = {};

/** Take the hello's `capabilities` (the whole table, replacing the last). */
export function setCapabilities(capabilities) {
  current = capabilities && typeof capabilities === 'object' ? { ...capabilities } : {};
}

/** Whether a named capability is on for this screen. */
export function can(name) {
  return current[name] === true;
}

/** A capability's value (a number, a list), or `fallback` when the server did not say. */
export function capability(name, fallback = null) {
  return current[name] ?? fallback;
}
