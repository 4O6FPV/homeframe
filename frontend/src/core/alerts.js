/**
 * Live alerts, as the server computed them.
 *
 * Deliberately not derived here. An alert is a state *plus a duration* — "the
 * garage has been open for ten minutes", not "the garage is open" — and a
 * duration needs somebody to remember when it started. Four panels each
 * keeping their own stopwatch give four answers, and the one that reconnected
 * most recently thinks every open door has just opened. So the server keeps
 * the clock and this holds what it last said.
 *
 * A module-level cache rather than per-widget state, because three surfaces
 * show alerts — the resting screen, the summary strip and a board card — and
 * they must agree. Two of them disagreeing about whether the back door is
 * unlocked is worse than neither of them saying so.
 */

// Statically imported, not dynamic. A dynamic import is a separate chunk
// fetched at tap time, and the moment somebody taps an alert is exactly the
// moment a panel may have lost the server it would fetch it from.
import { runAction } from './actions.js';
import { isolate } from './format.js';
import { isIgnored } from './ignored.js';

const listeners = new Set();

let alerts = [];
let loaded = false;
/** Which alerts this dashboard shows. See `setAlertScope`. */
let scope = { alerts: true, rules: [] };
/** The panel this page IS, so it cannot announce its own death. */
let selfPanelId = null;

/** Entities that are the fleet's own health rather than the house's. */
const FLEET_PREFIX = 'panel.';
export const isFleetAlert = (alert) =>
  String(alert?.entity_id ?? '').startsWith(FLEET_PREFIX);

/**
 * Which panel this page is.
 *
 * `liveness_seen` is the KEEPER's timestamp — written by `POST /api/agent/report`
 * and the Fully bridge poll, never by the browser (ENDPOINT-CONTRACT.md). So an
 * agent that dies under a perfectly healthy Chromium makes that Chromium the one
 * screen in the house telling you it is offline: the right value about the wrong
 * subject, on the glass.
 *
 * Filtered here rather than in the strip so all four surfaces — the strip, the
 * board card, the resting face and the photo frame — get it at once and cannot
 * drift apart. A viewer session has no `panel_id` and excludes nothing, which is
 * right: a phone should hear about every wall. The one case that goes unsaid is a
 * single-panel house, and a single-panel house has nobody to tell.
 */
/** The room this panel is in (hello's `room_id`): a house alert HA aimed at
 * other rooms is not this glass's business. A phone has no room and sees all. */
let selfRoom = null;
export function setSelfRoom(roomId) {
  selfRoom = roomId ? String(roomId).toLowerCase() : null;
  for (const listener of listeners) listener(visibleAlerts());
}

export function setSelfPanel(panelId) {
  selfPanelId = panelId ? String(panelId) : null;
  for (const listener of listeners) listener(visibleAlerts());
}

/** What is wrong right now, worst first. */
export function currentAlerts() {
  return alerts;
}

/** Whether the server has told us anything yet. */
export function alertsLoaded() {
  return loaded;
}

/**
 * Replace the set. Called from the socket, and once from a fetch on cold load.
 *
 * Listeners are only told when something actually changed. A panel repainting
 * its alert area every time a light changes would animate for no reason, and
 * on the resting screen that is a moving element in a dark room at 3am.
 */
export function setAlerts(next) {
  const list = Array.isArray(next) ? next : [];
  const same = loaded && list.length === alerts.length
    && list.every((alert, index) => {
      const before = alerts[index];
      return before
        && before.entity_id === alert.entity_id
        && before.rule_id === alert.rule_id
        && before.text === alert.text;
    });
  alerts = list;
  loaded = true;
  if (same) return;
  // The VISIBLE set, as `setAlertScope` has always handed it. One meaning for
  // one callback: a listener that used its argument would otherwise have seen
  // a panel's own death here and not from the other two entry points.
  for (const listener of listeners) listener(visibleAlerts());
}

export function onAlerts(listener) {
  listeners.add(listener);
  // Called immediately with what we already have, so a surface mounted after
  // the socket message does not sit empty until the next change.
  if (loaded) listener(visibleAlerts());
  return () => listeners.delete(listener);
}

/**
 * How long, in a glance. "12m", "2h", "1d".
 *
 * `sinceText` keeps the long form for the sheet and the two resting faces, which
 * are read at rest and want the arithmetic already done. The strip is read on the
 * way past and its budget is chips, not sentences. Same 60-second floor and the
 * same empty string below it, so the two never disagree about where a duration
 * starts being worth saying.
 */
export function sinceShort(seconds) {
  const value = Number(seconds);
  if (!Number.isFinite(value) || value < 60) return '';
  const minutes = Math.floor(value / 60);
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h`;
  return `${Math.floor(hours / 24)}d`;
}

/**
 * How long something has been wrong, in words.
 *
 * Rounded hard on purpose. "Open for 23 minutes" invites you to work out
 * whether that is a problem; "open for 20 minutes" is the same fact with the
 * arithmetic already done.
 */
export function sinceText(seconds) {
  const value = Number(seconds);
  if (!Number.isFinite(value) || value < 60) return '';
  const minutes = Math.floor(value / 60);
  // 58 minutes rounds to the hour, not to "60 min".
  const fives = Math.max(1, Math.round(minutes / 5) * 5);
  if (minutes < 60 && fives < 60) return `${fives} min`;
  const hours = Math.max(1, Math.floor(minutes / 60));
  if (hours < 24) return hours === 1 ? '1 hour' : `${hours} hours`;
  const days = Math.floor(hours / 24);
  return days === 1 ? '1 day' : `${days} days`;
}

/** Reset — for tests, and for a panel that has been reassigned. */
export function resetAlerts() {
  alerts = [];
  loaded = false;
  scope = { alerts: true, rules: [] };
  selfPanelId = null;
  selfRoom = null;
  listeners.clear();
}


/**
 * The alerts this dashboard has asked to see.
 *
 * The server computes the live set once for the whole house — one clock — and
 * each panel decides which of them are its business. The bedroom wants the
 * garage and the front door promptly; the workshop wants neither.
 *
 * An empty `alert_rules` means *every* rule, and that is the case worth being
 * careful about. The same shape on `people` was read the other way once — as
 * "these zero people" — and every dashboard nobody had configured silently
 * stopped saying who was home. An empty list is the unconfigured default here,
 * not a selection of nothing.
 *
 * A NON-empty one is the same class of mistake caught from the other side, and
 * that is the fleet carve-out below: a list curated in June cannot opt into a
 * rule written in September.
 */
/** Raised by Home Assistant through script.house_alert (backend alerts/house.py). */
export const isHouseAlert = (alert) => String(alert?.rule_id ?? '').startsWith('house:');

export function visibleAlerts() {
  if (scope.alerts === false) return [];
  return alerts.filter((alert) => {
    const entityId = String(alert?.entity_id ?? '');
    // Never about the panel you are reading. See setSelfPanel.
    if (selfPanelId && entityId === `${FLEET_PREFIX}${selfPanelId}`) return false;
    /* "Never mention this entity anywhere" is the one rule with no exceptions,
     * and until now it reached only the state-derived surfaces (core/ignored.js
     * filters state maps; nothing filtered alerts). `isIgnored` answers false
     * until the list loads (`loadIgnored()` fires at boot and nothing waits on
     * it), so a cold panel says everything and then settles — the same order
     * every other derived surface already follows. */
    if (isIgnored(entityId)) return false;
    /* A room-interest list cannot opt into a fleet fact.
     *
     * `alert_rules` answers "which of the house's alerts does THIS room care
     * about" — the bedroom wants the garage and the front door promptly; the
     * workshop wants neither. A panel being dark is not a room's business, it
     * is the fleet's, and a list curated in June cannot opt into a rule written
     * in September. Measured: e2e/fixtures/boards/bedroom.json carries
     * alert_rules ["garage_open","doors_unlocked","safety"], so without this
     * carve-out `panel_offline` is dropped outright on exactly the board
     * somebody took the trouble to configure — which is the defect.
     *
     * The carve-out is a real hole in a real filter and the ways to close it
     * stay explicit and discoverable, which is what makes it defensible rather
     * than sneaky: `ambient.alerts === false`, the strip's `alerts: false`, the
     * strip's `exclude` list, and the house-wide ignore list above. */
    if (isFleetAlert(alert)) return true;
    // Home Assistant's own alerts (script.house_alert): HA already decided they
    // matter to the house, and no room list written before them can name them.
    if (isHouseAlert(alert)) {
      const rooms = Array.isArray(alert.rooms) ? alert.rooms : [];
      return !rooms.length || !selfRoom || rooms.includes(selfRoom);
    }
    if (!scope.rules.length) return true;
    return scope.rules.includes(alert.rule_id);
  });
}

/**
 * Tell the module which alerts this dashboard cares about.
 *
 * Set once when the dashboard mounts rather than passed to each surface. The
 * whole reason this module holds the alerts at module level is so the resting
 * screen, the summary strip and the board card cannot disagree; threading the
 * selection through three widget contexts would hand that property straight
 * back.
 */
export function setAlertScope(ambient = {}) {
  scope = {
    alerts: ambient?.alerts !== false,
    rules: Array.isArray(ambient?.alert_rules) ? ambient.alert_rules : [],
  };
  for (const listener of listeners) listener(visibleAlerts());
}

/**
 * What to do about an alert, if there is an obvious thing.
 *
 * An alert that can only be *read* is half a control. "Garage left open" on a
 * wall is a fact you then have to go and act on somewhere else — and the
 * somewhere else is a tile that may not even be on the page you are looking
 * at. The remedy is nearly always singular and obvious, so the alert should
 * carry it.
 *
 * Derived from the entity's domain rather than stored on the rule, so a rule
 * somebody writes for a door they installed this afternoon gets the same
 * behavior without having to describe it. Returns null when there is no one
 * obvious answer — a smoke alarm is not something a dashboard should offer to
 * silence, and a `problem` sensor has no inverse at all.
 */
export function remedyFor(alert) {
  /* The server says it now (backend alerts/remedy.py), for the walls and the
   * TVs alike: one answer, so OK on a TV remote and the wall's chip can never
   * offer different fixes for the same door. `remedy: null` is an answer too
   * ("nothing obvious"). The mapping below is for a payload without the field:
   * an older server, and a screen's own health (`panel.*`), sent as it was. */
  if (alert && Object.prototype.hasOwnProperty.call(alert, 'remedy')) {
    const given = alert.remedy;
    return given && typeof given.service === 'string' && given.service.includes('.')
      ? { service: given.service, label: String(given.label ?? ''), verb: String(given.verb ?? '') }
      : null;
  }
  const entityId = alert?.entity_id ?? '';
  const domain = entityId.split('.')[0];

  switch (domain) {
    case 'cover':
      return { service: 'cover.close_cover', label: 'Close it', verb: 'Close' };
    case 'lock':
      return { service: 'lock.lock', label: 'Lock it', verb: 'Lock' };
    case 'switch':
      return { service: 'switch.turn_off', label: 'Turn it off', verb: 'Turn off' };
    case 'light':
      return { service: 'light.turn_off', label: 'Turn it off', verb: 'Turn off' };
    case 'fan':
      return { service: 'fan.turn_off', label: 'Turn it off', verb: 'Turn off' };
    default:
      // `binary_sensor` lands here on purpose. A door sensor reporting open
      // has no service that closes a door, and offering one that silently
      // does nothing is worse than offering nothing.
      return null;
  }
}

/**
 * Act on an alert, asking first.
 *
 * These are exactly the actions FR-SEC-5 calls sensitive — a lock, a garage —
 * so this goes through the same `runAction` path as a tile rather than calling
 * the service directly. That is what makes the PIN apply: a shortcut that
 * bypassed it would be a way to open a garage door from an alert without one.
 */
export async function actOnAlert(alert, ctx) {
  // A house alert is about the house, not one entity: nothing to open.
  if (isHouseAlert(alert)) return false;
  const remedy = remedyFor(alert);
  if (!remedy) {
    ctx.openMoreInfo?.(alert.entity_id);
    return false;
  }

  await runAction(
    {
      action: 'call-service',
      service: remedy.service,
      confirm: true,
      // Names the thing, because a panel on a wall is read by people who did
      // not tap it and "Are you sure?" over an unattended screen is a
      // question about nothing.
      confirm_text: `${remedy.verb} ${isolate(alert.text.replace(/ is .*$/, ''))}?`,
      entity_id: alert.entity_id,
    },
    ctx,
    alert.entity_id,
  );
  return true;
}

/**
 * A critical alert wakes the glass (UC-27): a resting or night screen put the
 * card over its dark rest face, dim and small, and a smoke alarm must be
 * impossible to miss. Each critical alert wakes once, when it first arrives;
 * the rest's own idle rule takes the screen back down after it is answered.
 * `wake` does what an alarm ringing does (runtime/boot-directives.js).
 */
export function createCriticalWake(wake) {
  const seen = new Set();
  return (list) => {
    // The doorbell too (backend moments/doorbell.py): someone is at the door now,
    // and the server sends it only to rooms that are awake.
    const critical = (list ?? []).filter((a) => a?.severity === 'critical' || a?.kind === 'doorbell');
    const keys = new Set(critical.map((a) => a.rule_id ?? a.key ?? a.text));
    let fresh = false;
    for (const key of keys) {
      if (!seen.has(key)) fresh = true;
    }
    for (const key of [...seen]) if (!keys.has(key)) seen.delete(key);
    for (const key of keys) seen.add(key);
    if (fresh) wake();
  };
}
