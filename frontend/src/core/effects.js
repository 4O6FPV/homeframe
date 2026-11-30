/**
 * Light effects, treated as state worth keeping.
 *
 * A brightness command and a running effect are independent facts about a
 * light, but not every integration treats them that way: the Govee lamp
 * answers a plain `turn_on {brightness}` by dropping its effect and going
 * white. Dimming a lamp must never *restyle* it, so every brightness call in
 * the app re-asserts the effect the light was already running. For lights
 * with no effect the call is exactly what it always was.
 */

import { isActive } from './format.js';

// What firmwares report when nothing is running: "None" (HA's own idle
// value), "Off", and WLED's "Solid". Naming these would claim an effect on
// every plain white light in the house.
const NO_EFFECT = /^(none|off|solid)$/i;

/** Whether this effect name means "nothing running" — firmware-idle spellings. */
export function isIdleEffect(name) {
  return typeof name === 'string' && NO_EFFECT.test(name.trim());
}

/**
 * The name that *stops* an effect on this light, chosen from its own list.
 *
 * Sending an effect the device does not list is a call some integrations
 * reject outright, so the light's own idle spelling wins ("Solid" on WLED,
 * "None" or "Off" elsewhere); HA's generic "None" is the fallback for lights
 * that list no idle entry at all.
 */
export function idleEffect(effectList) {
  const list = Array.isArray(effectList) ? effectList : [];
  return list.find((name) => isIdleEffect(name)) ?? 'None';
}

/** The effect a light is actually running, or null. */
export function activeEffect(state) {
  const effect = state?.attributes?.effect;
  if (!isActive(state) || typeof effect !== 'string') return null;
  const trimmed = effect.trim();
  return !trimmed || NO_EFFECT.test(trimmed) ? null : trimmed;
}

/** Service data for one light's brightness change, effect kept if running. */
export function brightnessData(state, brightness) {
  const effect = activeEffect(state);
  return effect ? { brightness, effect } : { brightness };
}

/**
 * Brightness calls for a whole group, each light keeping its own effect.
 *
 * One bulk call per *distinct* effect rather than one per light — the same
 * shape as the covers' per-travel-limit split. A group of plain lights still
 * costs exactly one call.
 *
 * @returns {Array<[object, string[]]>} pairs of [serviceData, entityIds]
 */
export function groupBrightnessCalls(entityIds, states, brightness) {
  const byEffect = new Map();
  for (const entityId of entityIds) {
    const effect = activeEffect(states?.[entityId]) ?? '';
    if (!byEffect.has(effect)) byEffect.set(effect, []);
    byEffect.get(effect).push(entityId);
  }
  return [...byEffect.entries()].map(([effect, ids]) => [
    effect ? { brightness, effect } : { brightness },
    ids,
  ]);
}

/**
 * Brightness calls for a *relative* group move, where each member has its own
 * target. Batched by outcome — every light landing on the same brightness with
 * the same running effect shares one call, and the ones landing at zero share
 * one `turn_off` — so a six-lamp drag is still two or three calls, not six.
 *
 * @param {Array<[string, number]>} targets pairs of [entityId, level 0–100]
 * @returns {Array<[string, object, string[]]>} [service, serviceData, entityIds]
 */
export function memberBrightnessCalls(targets, states) {
  const off = [];
  const byOutcome = new Map();
  for (const [entityId, level] of targets ?? []) {
    if (level <= 0) {
      off.push(entityId);
      continue;
    }
    const brightness = Math.max(1, Math.round((level / 100) * 255));
    const effect = activeEffect(states?.[entityId]) ?? '';
    const key = `${effect}\u0000${brightness}`;
    if (!byOutcome.has(key)) byOutcome.set(key, { brightness, effect, ids: [] });
    byOutcome.get(key).ids.push(entityId);
  }
  const calls = [...byOutcome.values()].map(({ brightness, effect, ids }) => [
    'turn_on',
    effect ? { brightness, effect } : { brightness },
    ids,
  ]);
  // Zero is `turn_off`, not `turn_on {brightness: 0}` — the latter is an
  // undefined shape some integrations reject and others treat as "on, dark".
  if (off.length) calls.push(['turn_off', {}, off]);
  return calls;
}

