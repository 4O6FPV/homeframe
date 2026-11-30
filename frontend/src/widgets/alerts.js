/**
 * The alerts card — everything that is wrong, in one place, on the board.
 *
 * The resting screen shows three of these and the summary strip shows a count,
 * and both are deliberately partial: one is read from across a room in about a
 * second, the other is chrome you pass on the way to something else. Neither is
 * somewhere you can stand and go through the list. This card is that place, and
 * it is the reason the alert set is a shared cache rather than three private
 * ones — three surfaces disagreeing about whether the back door is unlocked is
 * worse than none of them saying so. See `core/alerts.js`.
 *
 * Nothing here decides what an alert is. An alert is a state *plus a duration*
 * — "the garage has been open for ten minutes", not "the garage is open" — and
 * a duration needs exactly one clock, which the server keeps.
 *
 * Unlike the two ambient surfaces this one does say something when there is
 * nothing to say, and that is the deliberate difference: a card somebody has
 * placed on a board occupies its cell whether or not it has news, so a blank
 * rectangle would read as broken rather than as good news. "All clear" is the
 * answer to a question the card is visibly asking. It says it only once the
 * server has actually told us something, because a panel that has not heard
 * from its server yet knows nothing and must not claim otherwise.
 */

import {
  actOnAlert, alertsLoaded, isFleetAlert, onAlerts, sinceText, visibleAlerts,
} from '../core/alerts.js';
import { el, icon as iconEl, setText } from '../core/dom.js';
import { isolateIn } from '../core/format.js';
import { ICONS } from '../core/icons.js';

/** One line: what is wrong, and how long it has been wrong for. */
function alertRow(alert, live) {
  const since = sinceText(alert.seconds);
  /* A dark panel is information, not an action (D12).
   *
   * `remedyFor` has no rung for a `panel.` entity and `actOnAlert` falls back
   * to `ctx.openMoreInfo(alert.entity_id)` — a detail sheet over a state that
   * does not exist, an unknown readout and no controls, handed to the operator
   * in the middle of an outage. There is no service that reboots a Pi from
   * here. So the row is a <div> and not a button, the same answer the strip's
   * panel-health sheet settled on, and for the same reason it is not a
   * `disabled` button: disabling greys the most urgent thing on the card so it
   * reads as the least available, and still announces a control that is not
   * there. The row keeps `.hd-alerts__item` — it is the same line, at full
   * strength — and adds a modifier that only takes the pointer away. */
  const report = isFleetAlert(alert);
  return el(report ? 'div' : 'button', {
    // Severity is a colour, not a badge — a word saying "critical" takes longer
    // to parse than the colour it is written in.
    class: [
      'hd-alerts__item',
      `is-${alert.severity ?? 'warning'}`,
      report ? 'hd-alerts__item--report' : null,
    ],
    attrs: { type: report ? null : 'button', 'data-entity': alert.entity_id },
    children: [
      el('span', {
        class: 'hd-alerts__icon',
        children: [iconEl(ICONS.alert, { size: 20 })],
      }),
      el('span', { class: 'hd-alerts__text', text: isolateIn(alert.text, alert.name) }),
      // "for 20 minutes" is the difference between a door somebody is walking
      // through and one that was left.
      since ? el('span', { class: 'hd-alerts__age', text: `for ${since}` }) : null,
    ],
    on: report ? {} : {
      // Reading it and dealing with it, one tap apart. A list you cannot act on
      // is a list that sends you to find your phone.
      // Offers the fix rather than a read-only dialog: a garage left open
      // wants closing, and `actOnAlert` falls back to more-info when there
      // is no obvious remedy.
      click: () => actOnAlert(alert, live()),
    },
  });
}

export default {
  type: 'alerts',
  displayName: 'Alerts',
  category: 'system',
  defaultSize: { w: 8, h: 4 },
  minSize: { w: 4, h: 2 },

  configSchema: [
    { key: 'name', type: 'text', label: 'Title', default: 'Alerts' },
    { key: 'max', type: 'number', label: 'How many to show', default: 6 },
    { key: 'quiet_text', type: 'text', label: 'When nothing is wrong', default: 'All clear' },
  ],

  render(ctx) {
    const title = el('div', { class: 'hd-alerts__title' });
    const list = el('div', { class: 'hd-alerts__list' });
    const quiet = el('div', { class: 'hd-alerts__quiet' });
    const root = el('div', {
      class: 'hd-alerts',
      // A live region, because the point of the card is that a new alert
      // appears without anybody having navigated to it. Polite: even a critical
      // alert is not worth cutting a screen reader off mid-sentence, and the
      // panel is usually the only thing in the room saying anything anyway.
      attrs: { role: 'status', 'aria-live': 'polite' },
      children: [title, list, quiet],
    });
    root._refs = { title, list, quiet, signature: null };
    this.update(root, ctx);
    // `_destroy` on the element, not a widget method: that is the hook the
    // renderer calls when a tile leaves the page, and a subscription that
    // outlives its card repaints a detached node on every page change.
    //
    // Subscribed rather than left to the state tick, because alerts arrive on
    // their own message — a door unlocking at 3am in a house where nothing else
    // is happening produces no state batch at all.
    root._destroy = onAlerts(() => {
      if (root.isConnected) this.update(root, root._ctx ?? ctx);
    });
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    // The live context on the element, so a row tapped an hour after it was
    // drawn opens more-info against current state rather than the state as it
    // was when the card was built.
    root._ctx = ctx;
    const live = () => root._ctx ?? ctx;

    // Capped, and by configuration rather than by taste: a card two rows tall
    // and a card half a board tall want different numbers, and a list that
    // overflows its cell is a list whose last line nobody can reach.
    const max = Math.max(1, Number(ctx.config?.max ?? 6) || 6);
    const alerts = visibleAlerts().slice(0, max);

    const heading = ctx.config?.name ?? 'Alerts';
    setText(refs.title, heading);
    refs.title.hidden = !heading;

    // "Nothing wrong" and "nobody has told us yet" are different answers, and a
    // panel whose server is rebooting must not give the reassuring one.
    const quietText = alertsLoaded() ? (ctx.config?.quiet_text ?? 'All clear') : '';
    setText(refs.quiet, quietText);
    refs.quiet.hidden = alerts.length > 0 || !quietText;
    root.dataset.quiet = alerts.length ? 'false' : 'true';

    // Rebuilt only when something *visible* changes. `seconds` climbs on every
    // push from the server, so keying on it would replace every row several
    // times a minute; keying on the words it turns into means the rows are left
    // alone until "20 min" actually becomes "25 min".
    const signature = alerts
      .map((alert) => `${alert.rule_id}:${alert.entity_id}:${alert.severity}:${alert.text}:${sinceText(alert.seconds)}`)
      .join('|');
    if (signature === refs.signature) return;
    refs.signature = signature;

    refs.list.replaceChildren(...alerts.map((alert) => alertRow(alert, live)));
  },
};
