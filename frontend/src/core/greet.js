/**
 * A greeting from the server (`greet`, backend rules/looking.py): Frigate
 * recognised somebody at this screen. It never cuts in: it waits behind an
 * open sheet, the keyboard or a finger on the glass (the runtime's
 * user-active gate, core/activity.js), and one that waited past a minute is
 * stale — whoever it was for has walked on — and is dropped.
 *
 * A photo sent from a phone (`photo`) waits the same way, for as long as it
 * was sent to show: past that it would arrive after its own time was up.
 */

export const GREET_WAIT_MS = 60_000;

/** Calls `show(directive)` once nobody is in the middle of something, or never
 *  if that takes longer than `maxWaitMs`; returns the cancel. */
export function whenFreeToShow(activity, key, directive, show, maxWaitMs = (Number(directive?.seconds) || 60) * 1000) {
  if (!activity?.whenIdle) {
    show(directive);
    return () => {};
  }
  // A 1 ms quiet: only a surface that is open, or a finger that is down,
  // holds it — not the tap a moment ago that woke the screen.
  return activity.whenIdle(key, ({ overdue } = {}) => {
    if (!overdue) show(directive);
  }, { quietMs: 1, maxWaitMs });
}

/** Calls `show(directive)` once nobody is in the middle of something; returns the cancel. */
export function whenFreeToGreet(activity, directive, show) {
  return whenFreeToShow(activity, 'greet', directive, show, GREET_WAIT_MS);
}
