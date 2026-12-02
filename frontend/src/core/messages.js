/**
 * Messages for a person or a room (backend messages/, docs/MESSAGES.md), as
 * the server routed them to this screen: the whole list for this glass,
 * newest first, pushed as a `messages` directive and read cold from
 * `GET /api/messages/here`.
 *
 * A private one comes without its words (`masked`, `text: null`): the server
 * never sent them here. Show asks for them (`api.showMessage`), and they are
 * kept beside the list (`revealed`), so the next push, which still says
 * masked, does not take them back off the glass.
 */

const listeners = new Set();
let messages = [];
const revealed = new Map();

function told() {
  const list = getMessages();
  for (const listener of [...listeners]) {
    try {
      listener(list);
    } catch (error) {
      console.error('homeframe: messages listener threw', error);
    }
  }
}

export function setMessages(next) {
  messages = Array.isArray(next) ? next.filter((m) => m && m.id) : [];
  const ids = new Set(messages.map((m) => m.id));
  for (const id of [...revealed.keys()]) if (!ids.has(id)) revealed.delete(id);
  told();
}

/** The messages on this screen, a revealed one with its words. */
export function getMessages() {
  return messages.map((m) => (revealed.has(m.id) ? { ...m, text: revealed.get(m.id), masked: false, revealed: true } : m));
}

/** Its words, from Show: drawn at once, and kept across pushes. */
export function revealMessage(id, text) {
  if (!messages.some((m) => m.id === id)) return;
  revealed.set(id, String(text ?? ''));
  told();
}

/** Gone here at once (Got it); the push takes it off every other screen. */
export function dropMessage(id) {
  const before = messages.length;
  messages = messages.filter((m) => m.id !== id);
  revealed.delete(id);
  if (messages.length !== before) told();
}

/** Called with the messages on every change. Returns an unsubscribe. */
export function onMessages(listener) {
  listeners.add(listener);
  listener(getMessages());
  return () => listeners.delete(listener);
}

/**
 * Wakes a resting screen for a message that is new to it, as a critical alert
 * does: only one whose words are for this room (a private one on every screen
 * in the house is not worth lighting them all) or an urgent one.
 */
export function createMessageWake(wake) {
  const seen = new Set();
  return (list) => {
    const fresh = list.filter((m) => !seen.has(m.id));
    for (const m of list) seen.add(m.id);
    if (fresh.some((m) => m.urgent || !m.masked)) wake();
  };
}

/** For tests. */
export function resetMessages() {
  messages = [];
  revealed.clear();
  listeners.clear();
}
