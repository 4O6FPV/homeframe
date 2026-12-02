/**
 * The household's photographs, as the panel sees them.
 *
 * Presence arrives over the WebSocket like everything else, but a person's
 * *picture* does not: it is not entity state, it changes about twice a year,
 * and it is the same for every widget on every page. So it is fetched once per
 * boot and cached here.
 *
 * One in-flight request, shared. Three widgets asking at once during first
 * paint would otherwise open three connections for the same twelve rows, on a
 * device where the first paint is the part anyone notices.
 *
 * Failure is silent on purpose. A panel that cannot reach this endpoint should
 * fall back to initials and carry on — a household is perfectly legible without
 * photographs, and a missing decoration is not worth a toast.
 */

import { withBase } from '../core/base.js';

let cache = null;
// Every record in the server's order, kid profiles and people kept by Homeframe
// alone included (they have no entity id, so `cache` cannot hold them): whose
// calendar is whose reads these (core/calendar-owners.js).
let everyone = [];
let inFlight = null;
const listeners = new Set();

/** Reset for tests. */
export function _resetPeople() {
  cache = null;
  everyone = [];
  inFlight = null;
  listeners.clear();
}

/** Everyone the server listed, in its order: `[]` before the fetch lands. */
export function peopleList() {
  return everyone;
}

/** Whatever we know right now — `{}` before the fetch lands. */
export function peopleByEntity() {
  return cache ?? {};
}

/** One person's record, or null. Keyed by HA entity id, not by our own id. */
export function personFor(entityId) {
  return (cache ?? {})[entityId] ?? null;
}

/**
 * Call `listener` when the photographs arrive.
 *
 * Widgets render before the fetch completes — the dashboard must not wait on a
 * decoration — so they draw initials first and re-draw once this fires.
 */
export function onPeopleLoaded(listener) {
  if (cache) {
    listener(cache);
    return () => {};
  }
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function loadPeople(fetcher = fetch) {
  if (cache) return Promise.resolve(cache);
  if (inFlight) return inFlight;

  inFlight = fetcher(withBase('/api/people'), { credentials: 'same-origin' })
    .then((response) => (response.ok ? response.json() : { people: [] }))
    .then((body) => {
      const byEntity = {};
      everyone = (body?.people ?? []).filter((person) => person && typeof person === 'object');
      for (const person of everyone) {
        if (!person?.entity_id) continue;
        byEntity[person.entity_id] = person;
      }
      cache = byEntity;
      for (const listener of listeners) listener(cache);
      listeners.clear();
      return cache;
    })
    .catch(() => {
      // Cached as empty rather than left null: retrying on every render turns
      // one unreachable endpoint into a request per frame.
      cache = {};
      for (const listener of listeners) listener(cache);
      listeners.clear();
      return cache;
    })
    .finally(() => {
      inFlight = null;
    });

  return inFlight;
}

/**
 * How to draw a person's photograph inside a circle.
 *
 * The record stores a focal point and a zoom rather than a pixel crop, which
 * is what lets one upload render correctly at 36px on a card and 96px on the
 * resting screen. Translating that into CSS is two properties and belongs in
 * exactly one place.
 */
export function avatarStyle(person) {
  const crop = person?.crop;
  if (!crop) return {};
  return {
    objectPosition: `${(crop.focal_x ?? 0.5) * 100}% ${(crop.focal_y ?? 0.38) * 100}%`,
    transform: `scale(${crop.zoom ?? 1})`,
  };
}
