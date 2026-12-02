/**
 * The board a person tapped away from (runtime/home-return.js): kept across the
 * navigation to another board, so a quiet spell brings the screen back to it.
 * Its own small module: the boot's navigation and directives write it, and the
 * quiet spell's clock is loaded on demand (runtime/index.js).
 */

const WANDER_KEY = 'hd.home.board';

/** Remember the board a person is tapping away from, unless one is kept already. */
export function noteWander(fromBoard, storage = globalThis.localStorage) {
  if (!fromBoard) return;
  try {
    if (!storage.getItem(WANDER_KEY)) storage.setItem(WANDER_KEY, fromBoard);
  } catch {
    // Storage blocked: the screen goes home to the board it is on.
  }
}

/** The server moved the screen (a rule, a reassign): where it is now is home. */
export function forgetWander(storage = globalThis.localStorage) {
  try {
    storage.removeItem(WANDER_KEY);
  } catch {
    // Nothing kept.
  }
}

/** The board to go back to when it is not this one, else null; on the home board, forgets. */
export function wanderedFrom(dashboardId, storage = globalThis.localStorage) {
  let from = null;
  try {
    from = storage.getItem(WANDER_KEY);
  } catch {
    return null;
  }
  if (!from || from === dashboardId) {
    if (from) forgetWander(storage);
    return null;
  }
  return from;
}
