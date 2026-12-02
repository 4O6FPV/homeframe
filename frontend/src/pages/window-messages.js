/**
 * Messages for a person or a room on the window's attention card (backend
 * messages/, docs/MESSAGES.md): "For Sam, from Alex: the package is here".
 *
 * The same calm card the house's alerts use (window-attention.js), with one
 * row per message and one button: **Got it**, which takes it off every screen
 * at once. A private one (a message for Sam on a screen outside Sam's room)
 * comes without its words: the row says "Message for Sam" and **Show** asks
 * the server for them, here only.
 *
 * Each message opens the card once, when it first reaches this screen, as a
 * critical alert does; after that it waits on the card and in the quiet row's
 * pill until somebody answers it.
 */

import { dropMessage, revealMessage } from '../core/messages.js';
import { t } from '../core/i18n.js';
import { chip } from './window-parts.js';

/** How long a failed Show or Got it says so on its button. */
const SAID_MS = 4000;

/** The messages part of a window face: `w` is the face's shared state (pages/window.js). */
export function installMessages(w) {
  let entries = [];
  // Messages this screen has already raised the card for.
  const raised = new Set();

  function entryFor(m) {
    const who = String(m.for ?? '');
    const name = m.to_kind === 'room'
      ? t('messages.forRoom', { room: who })
      : m.masked ? t('messages.privateFor', { name: who })
      : m.from ? t('messages.forFrom', { name: who, from: String(m.from) })
      : t('messages.for', { name: who });
    const text = m.masked ? t('messages.privateHint') : String(m.text ?? '');
    return {
      rule_id: 'message',
      entity_id: '',
      key: `msg:${m.id}`,
      name,
      text,
      severity: 'info',
      kind: 'message',
      message: m,
    };
  }

  /** A button that says, for a moment, that it did not work. */
  function saying(node, error) {
    const span = node.querySelector('span');
    const was = span.textContent;
    node.classList.add('is-error');
    span.textContent = error?.message || t('messages.failed');
    setTimeout(() => {
      node.classList.remove('is-error');
      span.textContent = was;
    }, SAID_MS);
  }

  /** One message's row on the card (window-attention.js builds it). */
  function messageRow(entry, lead) {
    const m = entry.message;
    let busy = false;
    const button = m.masked
      ? chip(t('messages.show'), () => {
          if (busy) return;
          busy = true;
          Promise.resolve(w.live.api?.showMessage?.(m.id))
            .then((body) => revealMessage(m.id, body?.text ?? ''), (error) => saying(button, error))
            .finally(() => { busy = false; });
        }, { solid: true, label: t('messages.showLabel', { name: String(m.for ?? '') }) })
      : chip(t('messages.gotIt'), () => {
          if (busy) return;
          busy = true;
          // Off this glass at once; the push takes it off every other screen.
          // A Got it the server did not hear comes back with the next push.
          dropMessage(m.id);
          Promise.resolve(w.live.api?.messageSeen?.(m.id)).catch(() => {});
        }, { solid: true });
    const lines = [entry.text, m.urgent ? t('messages.urgent') : null].filter(Boolean);
    return w.attentionRowOf(entry.name, lines, [button], lead, 'is-message');
  }

  function messageEntries() {
    return entries;
  }

  /** The messages for this screen changed (core/messages.js): subscribed at
   *  the end of the face's setup (pages/window.js), as the alerts are. */
  function messageList(list) {
    entries = list.map(entryFor);
    const ids = new Set(list.map((m) => m.id));
    for (const id of [...raised]) if (!ids.has(id)) raised.delete(id);
    // Through the alert list, so the card and the quiet row's pill say it too.
    w.alertList(w.serverAlerts ?? []);
    const fresh = list.filter((m) => !raised.has(m.id));
    for (const m of fresh) raised.add(m.id);
    if (fresh.length) w.openAttention();
  }

  Object.assign(w, { messageRow, messageEntries, messageList });
}
