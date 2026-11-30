/**
 * The strip's reading of the server's alerts: the fleet's and the house's,
 * and how loud and how worded each chip is. Split out of `status.js`.
 */

import { isFleetAlert, sinceShort, visibleAlerts } from '../../core/alerts.js';
import { isolate } from '../../core/format.js';

/**
 * This strip's view of the alert set, split into the fleet's and the house's.
 *
 * The strip's `exclude` reaches alerts for the first time. It only ever
 * reached the category pass (`summarise`), so a panel you had told THIS strip
 * to stop mentioning would have come straight back as an alert. `exclude` is
 * filtered here and the house-wide ignore list in `core/alerts.js`, because
 * each filter belongs to the level whose configuration it reads: putting
 * `exclude` in the shared function would silently apply one widget's list to
 * the photo frame. `exclude` is a list of exact entity ids (`summarise` tests
 * `skip.has(entityId)`), so `panel.workshop` is a legal entry and behaves like
 * every other exclusion.
 *
 * One function, called by the chip and by its sheet, so the two cannot drift.
 */
export function partitionAlerts(ctx, exclude = []) {
  const visible = ctx?.config?.alerts === false
    ? []
    : visibleAlerts().filter((a) => !exclude.includes(a.entity_id));
  return {
    panelDown: visible.filter(isFleetAlert),
    alerts: visible.filter((a) => !isFleetAlert(a)),
  };
}

/**
 * "Kitchen panel offline 2h" for one; "2 panels offline" for more.
 *
 * Composed from the wire's `name` rather than parsed out of `text`: the rule's
 * sentence is editable in the admin by design, so anything reading it would
 * break the first time somebody rewrote it.
 *
 * The operator's registered name is used verbatim and the word "panel" is added
 * only when that name does not already end in it — a panel called "Kitchen" reads
 * "Kitchen panel offline" and one called "Kitchen Panel" reads "Kitchen Panel
 * offline". Not lower-cased and not stripped: it is the operator's name for the
 * thing, and a chip that says "Kitchen Panel panel offline" is a chip nobody wrote.
 *
 * Falls back to the entity id's tail, then to a neutral noun, and never to the
 * rendered sentence. The frontend and the backend deploy separately, so a panel
 * running this bundle against an older image must still say something true.
 */
export function panelPhrase(list) {
  if (list.length !== 1) return `${list.length} panels offline`;
  const [alert] = list;
  const since = sinceShort(alert?.seconds);
  const raw = String(alert?.name ?? '').trim()
    || String(alert?.entity_id ?? '').split('.')[1]
    || 'A panel';
  const subject = /\bpanel$/i.test(raw) ? isolate(raw) : `${isolate(raw)} panel`;
  return since ? `${subject} offline ${since}` : `${subject} offline`;
}

/** The loudest thing the server is saying, which decides how loud the chip is. */
export function worstSeverity(alerts) {
  return alerts.some((alert) => alert.severity === 'critical') ? 'critical' : 'warning';
}
