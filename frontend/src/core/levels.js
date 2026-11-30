/**
 * Group level arithmetic — one definition for the card, the sheet, and the drag.
 *
 * Before this module the tile averaged "members that report a position"
 * (`entity-group.js summarise`) while the detail screen averaged "members that
 * are on" (`detail/group.js masterLevel`) — the same group read two different
 * numbers depending on where you looked. The owner's mental model is neither:
 * two lights, one off and one full, are "at 50%". An off member counts as
 * zero; it is a member of the group, not an absence from it.
 *
 * The same file owns the *relative* move. Dragging a group to 60% does not
 * set six members to 60 — it moves the average to 60 and carries every member
 * with it, preserving the differences between them: 0% and 100% at average 50
 * dragged to 60 is +10 on each — 10% and 100% (the full one clamps), never
 * two lamps forced identical. Nuance lives in the hold screen; the face drag
 * must not flatten it.
 */

import { isActive, isUnavailable, clamp } from './format.js';
import { toVisible } from './covers.js';

/**
 * One member's level on the 0–100 scale, or null when it cannot have one.
 *
 * - unavailable → null (excluded from the average; unreachable is not "0%")
 * - cover → `current_position`, mapped through its travel limit to the
 *   *visible* scale (a blind limited to 20–83 sitting at 83 is fully open as
 *   far as this house is concerned); a positionless cover reads by its state
 * - light → off is 0; on is brightness, or 100 for a non-dimmable light
 * - anything else → 100 when active, 0 when not
 */
export function memberLevel(state, domain, entityId = null) {
  if (!state || isUnavailable(state)) return null;
  if (domain === 'cover') {
    const position = state.attributes?.current_position;
    if (typeof position === 'number' && Number.isFinite(position)) {
      const visible = entityId ? toVisible(entityId, clamp(position, 0, 100)) : position;
      return clamp(visible ?? position, 0, 100);
    }
    return isActive(state) ? 100 : 0;
  }
  if (domain === 'light') {
    if (!isActive(state)) return 0;
    const brightness = state.attributes?.brightness;
    return typeof brightness === 'number' && Number.isFinite(brightness)
      ? clamp(Math.round((brightness / 255) * 100), 0, 100)
      : 100;
  }
  return isActive(state) ? 100 : 0;
}

/**
 * The levels of every available member, as `[entityId, level]` pairs.
 * Domain is resolved per entity — the safety strips deliberately mix domains.
 */
export function groupLevels(entityIds, states, fallbackDomain = '') {
  const pairs = [];
  for (const entityId of entityIds ?? []) {
    const domain = String(entityId).split('.')[0] || fallbackDomain;
    const level = memberLevel(states?.[entityId], domain, entityId);
    if (level != null) pairs.push([entityId, level]);
  }
  return pairs;
}

/** Rounded mean of the pairs, or null when nothing reports. */
export function groupAverage(pairs) {
  if (!pairs?.length) return null;
  const sum = pairs.reduce((total, [, level]) => total + level, 0);
  return Math.round(sum / pairs.length);
}

/**
 * Where each member lands when the *average* is dragged to `target`.
 *
 * Every member moves by the same delta and clamps at its own end stop. The
 * achieved average can therefore fall short of the target when members pin —
 * the instrument re-reads the truth afterwards rather than pretending. A
 * single-member group degenerates to "set it to the target", which is the
 * same arithmetic.
 *
 * @param {Array<[string, number]>} pairs from `groupLevels`
 * @param {number} target the average the finger asked for, 0–100
 * @param {{litOnly?: boolean}} [opts] lights: move only the lit members
 * @returns {Array<[string, number]>} `[entityId, newLevel]`, rounded
 */
export function relativeTargets(pairs, target, { litOnly = false } = {}) {
  if (!pairs?.length) return [];
  const current = groupAverage(pairs);
  const delta = clamp(target, 0, 100) - current;
  // A light that is off stays off: the drag dims what is lit and never lights
  // what is dark (owner request, 2026-11-04). With nothing lit, everything moves, so a
  // dark room still comes up.
  const lit = litOnly ? pairs.filter(([, level]) => level > 0) : [];
  return (lit.length ? lit : pairs)
    .map(([entityId, level]) => [entityId, clamp(Math.round(level + delta), 0, 100)]);
}

/**
 * Light groups opened down to their member lights (nested groups too),
 * de-duplicated. An HA light group turned on lights every member, which is
 * how a dimmer on "Office Lights" lit the lamp nobody had on.
 */
export function lightLeaves(entityIds, states) {
  const out = [];
  const seen = new Set();
  const walk = (id, depth) => {
    if (seen.has(id)) return;
    seen.add(id);
    const members = states?.[id]?.attributes?.entity_id;
    // Opened only when this screen knows every member: a member it has no
    // state for reads as off, so the kitchen's bar-light group (on, its bulbs
    // unknown here) dropped out of its own dimmer the moment the cabinets came
    // on, and the drag ended at 90% on the cabinets and 67% on the bar
    // (2026-11-27). Unknown members: the group is addressed as itself.
    const known = Array.isArray(members) && members.every((m) => states?.[m]);
    if (String(id).startsWith('light.') && Array.isArray(members) && members.length && known && depth < 4) {
      for (const member of members) walk(member, depth + 1);
    } else {
      out.push(id);
    }
  };
  for (const id of entityIds ?? []) walk(id, 0);
  return out;
}

/**
 * The lights a brightness change goes to: the member lights that are on, or
 * the given ids unchanged when none is (a dimmer on a dark room turns it on).
 */
export function dimTargets(entityIds, states) {
  const lit = lightLeaves(entityIds, states).filter((id) => isActive(states?.[id]));
  return lit.length ? lit : [...(entityIds ?? [])];
}

/**
 * The lights one gesture dims, chosen once: when its first command goes and
 * kept while the commands keep coming (a drag sends one every 250 ms). Chosen
 * again on every command, a drag that started on a dark room lit it at its
 * first step and then dimmed only what that had lit (2026-11-27).
 */
export function gestureTargets(pick, { holdMs = 1500, now = () => Date.now() } = {}) {
  let held = null;
  return () => {
    const at = now();
    if (!held || at - held.at > holdMs) held = { ids: pick(), at };
    held.at = at;
    return held.ids;
  };
}

/** `dimTargets` for one entity: a plain light is addressed as itself. */
export function dimTarget(entityId, states) {
  const members = states?.[entityId]?.attributes?.entity_id;
  return Array.isArray(members) && members.length ? dimTargets([entityId], states) : entityId;
}
