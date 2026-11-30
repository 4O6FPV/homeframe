/**
 * Family notes ("Pick up milk"), as the server keeps them (backend tv/notes.py):
 * the same notes the TVs show, for this screen's room and the whole house.
 * A module-level cache like the alerts', so every surface agrees; a note past
 * its `expires` (seconds since the epoch) is dropped on read, not on the next
 * push, so a wall that lost the server does not keep yesterday's note.
 */

const listeners = new Set();
let notes = [];

export function setNotes(next) {
  notes = Array.isArray(next) ? next : [];
  for (const listener of [...listeners]) {
    try {
      listener(getNotes());
    } catch (error) {
      console.error('homeframe: notes listener threw', error);
    }
  }
}

/** The live notes, newest first. */
export function getNotes(now = Date.now()) {
  return notes.filter((note) => !note.expires || note.expires * 1000 > now);
}

/** Called with the live notes on every change. Returns an unsubscribe. */
export function onNotes(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
