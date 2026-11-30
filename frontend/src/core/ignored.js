/**
 * Entities the panel should stop noticing on its own.
 *
 * Home Assistant calls a great many things a `media_player`. A Tesla is one. The
 * now-playing dock finds whatever is playing and puts it on the wall, which is
 * right until the thing playing is a podcast in a car on the driveway.
 *
 * Narrow on purpose: this hides an entity from the surfaces that *derive* their
 * own contents — the dock, the summary strip — and not from one you placed on a
 * dashboard. Putting a tile somewhere is an explicit statement that you want to
 * see it, and a setting that silently overrode that would be a mystery rather
 * than a preference.
 */

import { withBase } from '../core/base.js';

let cache = null;
let inFlight = null;

export function _resetIgnored() {
  cache = null;
  inFlight = null;
}

/** True when a derived surface should pretend this entity is not there. */
export function isIgnored(entityId) {
  return cache ? cache.has(entityId) : false;
}

/** Drop the ignored entries from a state map. */
export function withoutIgnored(states) {
  if (!cache || cache.size === 0) return states ?? {};
  const kept = {};
  for (const [entityId, state] of Object.entries(states ?? {})) {
    if (!cache.has(entityId)) kept[entityId] = state;
  }
  return kept;
}

export function loadIgnored(fetcher = fetch) {
  if (cache) return Promise.resolve(cache);
  if (inFlight) return inFlight;

  inFlight = fetcher(withBase('/api/ignored'), { credentials: 'same-origin' })
    .then((response) => (response.ok ? response.json() : null))
    .then((body) => {
      cache = new Set(body?.entity_ids ?? []);
      return cache;
    })
    .catch(() => {
      // Empty rather than null: retrying every render turns one unreachable
      // endpoint into a request per frame, and showing everything is the
      // behaviour without this feature.
      cache = new Set();
      return cache;
    })
    .finally(() => {
      inFlight = null;
    });

  return inFlight;
}
