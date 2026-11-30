/**
 * The strip's one duration-based report: things that have stopped answering.
 * Split out of `status.js`.
 */

import { isUnavailable } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { withoutIgnored } from '../../core/ignored.js';

/**
 * The category that could never be reached, on either side.
 *
 * "Long unavailability reaches the status strip" has been the contract since
 * the chrome doctrine was written, and it was structurally impossible in two
 * places at once: `summarise` dropped every unavailable entity before it could
 * be categorised, and the server's alert engine skipped dead states before rule
 * matching, so no alert rule could be written for it either. Between them, the
 * only thing in the house that ever said a sensor had stopped answering was the
 * sensor's own tile — which you have to already be looking at.
 *
 * It is deliberately not one of `CATEGORIES`. Those answer "is this on?" from
 * the state alone; this one is a state *plus a duration*, and the duration is
 * the entire point. A sensor unavailable for four seconds is Home Assistant
 * restarting, and a strip that announced it would announce it several times a
 * week for nothing. A sensor unavailable for twenty minutes is a battery, an
 * unplugged hub or a Zigbee router that fell off the mesh — a door nobody is
 * watching, reported as such. A television that is off is none of those things,
 * which is why whole domains are exempt: see `RESTING_UNAVAILABLE_DOMAINS`.
 *
 * The clock is the panel's own, which is honest here in a way it is not for
 * alerts: this measures how long *this panel* has seen the thing dead, and it
 * says so ("unresponsive"), where the server's alerts speak for the house.
 * A panel that just booted starts everything's clock at boot and stays quiet
 * for the threshold, which is the right kind of wrong — late, never invented.
 *
 * OVERRULED — and the argument above is kept whole because it was not wrong,
 * it was outvoted. USER-REPORTED, from the owner of the house: "I dont need
 * alerts bout like illuminnace senors being offline, not sure we need any
 * offline sensors honestly more just gates open doors unlocked whatever."
 *
 * Narrowing it one domain at a time (`RESTING_UNAVAILABLE_DOMAINS`, below)
 * answered the televisions and not the objection underneath them. The strip is
 * read for what the *house* is doing — a gate open, a door unlocked — and a
 * dead illuminance sensor is a maintenance fact wearing an exception's colour.
 * Every chip costs the same attention, so a category the household never acts
 * on spends the strip's budget teaching them to stop reading it, which is rule
 * 1 at the top of `status.js` lost from the other side: not inventory of what is
 * on, but inventory of what is broken.
 *
 * So the whole chip is opt-in: `unresponsive` on the widget's config, default
 * false. Off, no chip is produced and no clock is kept — the switch sits before
 * the bookkeeping, exactly as the domain skip does, so turning it on starts
 * every clock from that moment instead of announcing that half the house has
 * been dead since breakfast. On, everything argued above is true again
 * unchanged, `unresponsive_after` and the media skip included.
 *
 * What replaced it, for a household that does want a specific dead thing
 * reported: a rule in the server's alert engine (`backend/homeframe/alerts`),
 * which names entities and a duration and can say "the freezer sensor has been
 * unavailable for ten minutes". That engine no longer skips dead states before
 * rule matching — see `DEAD_STATES` in `alerts/engine.py` — so this is a real
 * path and not a consolation, and it is the *per-entity* answer where this chip
 * is the blanket one.
 *
 * The trade to weigh before flipping the default back: this chip reports every
 * dead thing in the house equally and needs no configuration; an alert rule
 * reports only the one that matters and has to be written. The house that ran
 * this ended up with 2,800 entities and one person reading the wall.
 */
export const UNRESPONSIVE = {
  key: 'unresponsive',
  icon: ICONS.alert,
  tone: 'alert',
  singular: 'unresponsive',
  plural: 'unresponsive',
  verb: 'unresponsive',
};

/** How long a thing must have been silent before it is worth saying. */
export const UNRESPONSIVE_AFTER_MS = 15 * 60_000;

/**
 * Domains where "unavailable" is a resting state, not a fault.
 *
 * USER-REPORTED: "idk why its saying whole house is unavailable or bedroom
 * kitchen whatever" — the kitchen panel wore a permanent red "Speakers
 * unavailable" chip. Read off that panel's own state snapshot: 103 entities
 * subscribed, 33 unavailable, and **all 33 were media_player**. Nothing in any
 * other domain was dead. They were, every one:
 *
 *   - Plex *client* entities (android_tv, shield, ios, web…) — the Plex server
 *     was healthy; these entities exist only while that client app is
 *     connected, so unavailable is where they live most of the day.
 *   - Televisions that were simply off (webOS, smart_tv, garage_tv, bedroom_tv).
 *   - Cast / ADB / browser targets that were off or closed.
 *   - Stale registry leftovers — whole_house, main_area, kitchen_2, and the
 *     DLNA renderer twins of Sonos speakers that are themselves fine.
 *
 * `UNRESPONSIVE` exists for "a battery, an unplugged hub or a Zigbee router
 * that fell off the mesh — a door nobody is watching". A television that is off
 * is none of those. In a house with a normal amount of AV gear the chip is lit
 * every hour of every day, and a chip that is always lit says nothing — which
 * breaks rule 1 above (exceptions, not inventory) exactly as loudly as a chip
 * that lies. So the check skips these domains and the strip goes quiet again.
 *
 * A household whose speakers really are always powered can have them back:
 * `unresponsive_media` on the widget's config. Off by default, because the
 * measured house is the common one.
 */
export const RESTING_UNAVAILABLE_DOMAINS = ['media_player'];

/**
 * Which entities have been unavailable long enough to be worth a chip.
 *
 * `since` is a Map the caller owns and this mutates: an entity that comes back
 * loses its clock entirely, so a device that flaps every few minutes never
 * accumulates toward the threshold — "unresponsive" has to mean *continuously*,
 * exactly as the server's alert delay does.
 *
 * Ignored entities are excluded, because "never mention this anywhere" has to
 * survive the thing breaking. So are entities the strip was told to skip.
 */
export function unresponsiveAfter(config) {
  const minutes = Number(config?.unresponsive_after);
  // Zero is a legal answer and means "say so at once" — a workshop panel
  // watching one sensor may genuinely want that. Anything unparseable falls
  // back rather than becoming zero, because `Number('')` is 0 and an empty
  // field must not turn the threshold off.
  if (!Number.isFinite(minutes) || minutes < 0) return UNRESPONSIVE_AFTER_MS;
  return minutes * 60_000;
}

/**
 * Whether this strip reports things that have stopped answering at all.
 *
 * The master switch the owner asked for, read as `=== true` for the same reason
 * `unresponsive_media` is: a board saved with `unresponsive: 'no'` on it must
 * not turn the chip on, and every non-empty string is truthy. The default lives
 * here as well as in the schema, because a board written before this key
 * existed has no answer to give and must get the quiet one.
 */
export function unresponsiveEnabled(config) {
  return config?.unresponsive === true;
}

/**
 * Which domains this strip declines to call unresponsive.
 *
 * One switch rather than a domain list in the config: the measured set is a
 * single domain, and asking a household to type "media_player" into a box is
 * asking it to know Home Assistant's vocabulary. Read the same way
 * `unresponsive_after` is — the config's answer, or the default.
 */
export function unresponsiveSkipDomains(config) {
  return config?.unresponsive_media === true ? [] : RESTING_UNAVAILABLE_DOMAINS;
}

export function unresponsiveEntities(
  states,
  since,
  {
    now = Date.now(),
    after = UNRESPONSIVE_AFTER_MS,
    exclude = [],
    skipDomains = RESTING_UNAVAILABLE_DOMAINS,
  } = {},
) {
  const visible = withoutIgnored(states);
  const skip = new Set(exclude);
  const resting = new Set(skipDomains);
  const alive = new Set();
  const ripe = [];

  for (const [entityId, state] of Object.entries(visible ?? {})) {
    if (!state || skip.has(entityId)) continue;
    if (!isUnavailable(state)) continue;
    // Before the clock, not after it: a skipped domain keeps no clock at all,
    // so turning the switch back on starts its entities from that moment
    // rather than claiming the TV has been broken since breakfast. Late, never
    // invented — the same rule a freshly booted panel follows.
    if (resting.has(entityId.split('.')[0])) continue;
    alive.add(entityId);
    if (!since.has(entityId)) since.set(entityId, now);
    if (now - since.get(entityId) >= after) ripe.push(entityId);
  }

  // Anything that answered again, or left the panel's subscription, forgets its
  // clock. Left in, a device that recovers and breaks again an hour later would
  // be reported as having been dead the whole time.
  for (const entityId of [...since.keys()]) {
    if (!alive.has(entityId)) since.delete(entityId);
  }
  // Consequence order within the category: the longest-silent first, so the
  // one that folds away is the one that broke most recently.
  ripe.sort((a, b) => since.get(a) - since.get(b));
  return ripe;
}

/* One broken integration is one problem, however many entities it owns.
 *
 * USER-REPORTED, twice: "See 15 unresponsive tag again". All fifteen were
 * calendars — every one, no devices at all — because a Google Calendar token
 * had expired and taken the whole integration with it. The strip counted
 * entities and said fifteen, which on a kitchen wall reads as the house
 * falling apart rather than as one thing to go and reconnect.
 *
 * The count is not wrong; it is unhelpful. `UNRESPONSIVE` exists for "a door
 * nobody is watching", and the honest report of one dead integration is its
 * name, not its entity count.
 *
 * Only when the whole set shares a domain. A genuinely broken house — some
 * sensors, a lock and a speaker — keeps its number, because then the number is
 * the story.
 */
const DOMAIN_PLURALS = {
  calendar: 'Calendars',
  media_player: 'Speakers',
  light: 'Lights',
  switch: 'Switches',
  sensor: 'Sensors',
  binary_sensor: 'Sensors',
  cover: 'Blinds',
  lock: 'Locks',
  camera: 'Cameras',
  climate: 'Thermostats',
  vacuum: 'Vacuums',
};

/**
 * "Calendars unavailable +2" — the big thing named, the rest still counted.
 *
 * The first cut only fired when EVERY dead entity shared a domain, and against
 * the real failure it fired never: reading the panel's own state stream showed
 * 13 calendars *and* 2 speakers, so the strip kept saying "15 unresponsive".
 * Designing the rule against the reported symptom instead of the reported data
 * is what made it useless.
 *
 * So: name the domain that owns three or more of them, and add what is left as
 * a count rather than swallowing it. Under-reporting a dead lock to keep the
 * label tidy would be the worse failure — the remainder is why the `+n` is not
 * optional.
 *
 * Null when nothing dominates, when the domain has no honest plural, or when
 * there are too few to be worth grouping. The caller falls back to the count,
 * which is the right answer for a house with several unrelated things down.
 */
export function unresponsiveLabel(entityIds) {
  if (entityIds.length < 3) return null;
  const groups = new Map();
  for (const id of entityIds) {
    const domain = String(id).split('.')[0];
    groups.set(domain, (groups.get(domain) ?? 0) + 1);
  }
  const [domain, size] = [...groups].sort((a, b) => b[1] - a[1])[0];
  if (size < 3) return null;
  const plural = DOMAIN_PLURALS[domain];
  if (!plural) return null;
  const rest = entityIds.length - size;
  return rest ? `${plural} unavailable +${rest}` : `${plural} unavailable`;
}
