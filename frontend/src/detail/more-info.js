/**
 * "More info": the detail screen for an entity, by what it is (issue 75).
 *
 * A light or a speaker has a screen of its own, part of the start-up bundle
 * (boards open them all the time). Everything else goes to the generic screen
 * (detail/entity.js, with its domain controls and history graph): reached by
 * holding a tile, which most screens are never asked to do. So that one is a
 * chunk of its own (core/lazy.js), fetched ahead in idle time after the first
 * paint; by the time a hand reaches for it, it opens as it always did. A hold
 * in the first moments of a boot waits for the chunk, the card it came from
 * marked busy, and only the last hold made while it loaded opens.
 */

import { domainOf } from '../core/format.js';
import { busyUntil, lazyPart } from '../core/lazy.js';
import { openLightDetail } from './light.js';
import { openMediaDetail } from './media.js';

export const entityDetail = lazyPart('entity detail', () => import('./entity.js')
  // Its stylesheet with it (entity.css): in before the first screen is drawn.
  .then(async (module) => { await module.styles(); return module; }));

/** The hold made while the chunk loads: the last one wins. */
let waiting = null;

/**
 * Open the detail screen for `entityId` (same signature as `openEntityDetail`).
 * Returns the screen when it opened now, null when it waits for its code.
 */
export function openMoreInfo(entityId, ctx, options = {}) {
  if (!entityId) return null;
  const domain = domainOf(entityId);
  if (domain === 'light') return openLightDetail(entityId, ctx, options);
  if (domain === 'media_player') return openMediaDetail(entityId, ctx, options);
  if (entityDetail.loaded) return entityDetail.loaded.openEntityDetail(entityId, ctx, options);
  const first = waiting === null;
  waiting = [entityId, ctx, options];
  if (first) {
    const loading = entityDetail.load().then((module) => {
      const asked = waiting;
      waiting = null;
      if (asked) module.openEntityDetail(...asked);
    }, (error) => {
      waiting = null;
      console.error('homeframe: the detail screen could not be loaded', error);
    });
    busyUntil(options.origin, loading);
  }
  return null;
}
