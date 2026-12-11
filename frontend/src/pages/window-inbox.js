/**
 * The household inbox on a wall (the house menu; backend api/inbox_wall.py).
 *
 * In a house that turned it on (Inbox settings → Approve on wall screens),
 * a wall lists what the inbox's reader proposed and nobody has decided yet.
 * A grown-up taps the ones they mean, then Approve or Decline, and types
 * their PIN on the keypad: one PIN for the lot, checked by the server and
 * never here. Nothing is edited on a wall; that is the phone's and the
 * admin's.
 *
 * The rows are the chore chart's (a tick and two lines), and the keypad is
 * its PIN pad: one look for "a grown-up says yes" on every wall.
 */

import { el } from '../core/dom.js';
import { formatTime, isolate } from '../core/format.js';
import { formatLocale, t } from '../core/i18n.js';
import { getJson, postJson } from '../runtime/api.js';
import { chartParts } from './window-chores.js';
import { chip, chips, label } from './window-parts.js';

const REFRESH_MS = 60_000;

/** The server's endpoints, as the sheet and the menu use them. */
export const inboxWallIo = {
  list: () => getJson('/api/wall-inbox'),
  decide: (action, pin, proposals) => postJson('/api/wall-inbox/decide', { action, pin, proposals }),
};

const dayWords = (date) => date.toLocaleDateString(formatLocale(), { weekday: 'short', month: 'short', day: 'numeric' });
/** A plain day ("2026-03-12") as that day here, not midnight somewhere else. */
const plainDay = (text) => {
  const [y, m, d] = String(text).slice(0, 10).split('-').map(Number);
  return new Date(y, (m || 1) - 1, d || 1);
};

/** What a proposal's second line says: what it is, when, where. */
export function proposalWords(proposal) {
  const parts = [t(`inboxWall.kind.${proposal.kind}`)];
  if (proposal.kind === 'event' && proposal.start) {
    if (proposal.all_day) parts.push(dayWords(plainDay(proposal.start)));
    else {
      const start = new Date(proposal.start);
      if (!Number.isNaN(start.getTime())) parts.push(`${dayWords(start)} ${formatTime(start)}`);
    }
    if (proposal.repeat) parts.push(proposal.repeat);
    if (proposal.location) parts.push(isolate(proposal.location));
  } else if (proposal.kind === 'todo' && proposal.due) {
    parts.push(t('inboxWall.due', { day: dayWords(plainDay(proposal.due)) }));
  } else if (proposal.kind === 'meal' && proposal.date) {
    parts.push(dayWords(plainDay(proposal.date)));
  }
  return parts.filter(Boolean).join(' · ');
}

const keyOf = (item, proposal) => `${item.id}/${proposal.id}`;

/**
 * The sheet. `io` is the server (inboxWallIo, or a test's stand-in); `say`
 * puts a short line on the glass; `onCount` tells the menu how many wait.
 */
export function inboxSheet(io = inboxWallIo, { say = () => {}, onCount = () => {} } = {}) {
  let view = null;
  let asking = null; // { action, digits } while the PIN pad is open
  let gone = false;
  let timer = null;
  const chosen = new Set();

  const body = chartParts.body();
  const root = el('div', { class: 'hd-inboxwall', children: [body] });

  const everything = () => (view?.items ?? []).flatMap((item) => item.proposals.map((p) => keyOf(item, p)));

  const take = (next) => {
    if (gone || !next) return;
    view = next;
    const still = new Set(everything());
    for (const key of [...chosen]) if (!still.has(key)) chosen.delete(key);
    onCount(view.enabled ? view.count ?? 0 : null);
    draw();
  };

  const load = async () => {
    try {
      take(await io.list());
    } catch {
      if (!view && !gone) body.replaceChildren(chartParts.empty(t('inboxWall.noAnswer')));
    }
  };

  function proposalRow(item, proposal) {
    const key = keyOf(item, proposal);
    const on = chosen.has(key);
    const words = proposal.error ? `${proposalWords(proposal)} · ${proposal.error}` : proposalWords(proposal);
    const node = chartParts.row({ on, name: proposal.title, words });
    node.addEventListener('click', () => {
      if (chosen.has(key)) chosen.delete(key);
      else chosen.add(key);
      draw();
    });
    return node;
  }

  const picked = () => (view?.items ?? []).flatMap((item) => item.proposals
    .filter((p) => chosen.has(keyOf(item, p)))
    .map((p) => ({ item: item.id, proposal: p.id })));

  function send() {
    const { action, digits } = asking;
    if (digits.length < 4) return say(t('inboxWall.pinShort'));
    root.querySelector('.hd-chores__pin')?.classList.add('is-pending');
    io.decide(action, digits, picked()).then((next) => {
      asking = null;
      chosen.clear();
      take(next);
      if (gone) return;
      if (next.failed?.length) say(next.failed[0].error || t('inboxWall.failed'));
      else say(t(action === 'approve' ? 'inboxWall.approved' : 'inboxWall.declined', { count: next.done ?? 0, name: isolate(next.by ?? '') }));
    }, (error) => {
      if (gone) return;
      // A wrong PIN keeps the pad, emptied; anything else closes it.
      asking = error?.code === 'pin_wrong' ? { action, digits: '' } : null;
      say(error?.message && error.status < 500 ? error.message : t('inboxWall.failed'));
      draw();
    });
  }

  /** A grown-up's PIN, typed here, checked by the server. */
  function pinPad() {
    const count = picked().length;
    const shown = chartParts.pinDots();
    const press = (key) => {
      if (key === 'back') asking.digits = asking.digits.slice(0, -1);
      else if (asking.digits.length < 12) asking.digits += key;
      shown.textContent = '•'.repeat(asking.digits.length) || ' ';
    };
    const okWords = t(asking.action === 'approve' ? 'inboxWall.approve' : 'inboxWall.decline');
    const keys = ['1', '2', '3', '4', '5', '6', '7', '8', '9', 'back', '0', 'ok'].map((key) => {
      if (key === 'back') return chip(null, () => press('back'), { iconName: 'backspace', label: t('inboxWall.delete') });
      if (key === 'ok') return chip(okWords, send, { solid: true });
      return chip(key, () => press(key));
    });
    return chartParts.pin({
      title: t(asking.action === 'approve' ? 'inboxWall.pinApprove' : 'inboxWall.pinDecline', { count }),
      dots: shown,
      keys,
      cancel: chip(t('inboxWall.cancel'), () => { asking = null; draw(); }),
    });
  }

  const ask = (action) => {
    if (!chosen.size) return say(t('inboxWall.chooseFirst'));
    asking = { action, digits: '' };
    draw();
  };

  function draw() {
    if (!view) return;
    if (!view.enabled) {
      body.replaceChildren(chartParts.empty(t('inboxWall.off')));
      return;
    }
    if (asking) {
      body.replaceChildren(pinPad());
      return;
    }
    if (!view.items.length) {
      body.replaceChildren(chartParts.empty(t('inboxWall.empty')));
      return;
    }
    const all = everything();
    const blocks = view.items.flatMap((item) => [
      label(item.by_name
        ? t('inboxWall.from', { title: isolate(item.title || t('inboxWall.untitled')), name: isolate(item.by_name) })
        : item.title || t('inboxWall.untitled')),
      chartParts.list(item.proposals.map((p) => proposalRow(item, p))),
    ]);
    body.replaceChildren(
      el('p', { class: 'hd-inboxwall__hint', text: t('inboxWall.hint') }),
      ...blocks,
      chips([
        chip(chosen.size ? t('inboxWall.approveCount', { count: chosen.size }) : t('inboxWall.approve'), () => ask('approve'), { solid: true }),
        chip(chosen.size ? t('inboxWall.declineCount', { count: chosen.size }) : t('inboxWall.decline'), () => ask('reject')),
        chosen.size < all.length
          ? chip(t('inboxWall.all'), () => { for (const key of all) chosen.add(key); draw(); })
          : chip(t('inboxWall.none'), () => { chosen.clear(); draw(); }),
      ], 'hd-inboxwall__actions'),
    );
  }

  return {
    title: t('inboxWall.title'),
    icon: 'list',
    wide: true,
    sections: [root],
    start: () => {
      void load();
      timer = setInterval(() => { if (!asking) void load(); }, REFRESH_MS);
    },
    paint: () => {},
    destroy: () => {
      gone = true;
      clearInterval(timer);
    },
  };
}
