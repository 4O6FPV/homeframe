/**
 * "The queue of a Music Assistant speaker changed" (#241): the server's
 * `up_next` frame (backend music/upnext.py), sent when a queue somebody listed
 * was edited (by anything) without its track changing. The Now Playing card
 * asks its list again. Carries which queue; a card ignores another room's.
 */

const listeners = new Set();

export function signalUpNext(queueId) {
  for (const fn of [...listeners]) fn(String(queueId ?? ''));
}

/** Called with the queue id when it changed. Returns an unsubscribe. */
export function onUpNext(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
