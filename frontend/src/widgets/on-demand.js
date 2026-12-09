/**
 * A board widget whose code loads on demand (core/lazy.js): the registry's
 * entry and a stand-in here, the widget itself in a chunk of its own.
 *
 * NFR-2 caps what a screen loads at start (scripts/check-bundle-budget.mjs).
 * A page-sized widget most screens only ever reach by a tap (the music page,
 * the media center) stays out of that: its part is fetched ahead in idle time
 * after the first paint, so by the time a page with it is drawn it renders as
 * it always did, synchronously. Only a page drawn before the part is in gets
 * the stand-in: the widget's own empty tile, swapped for the widget the moment
 * its code arrives (the kitchen's pages do the same, pages/kitchen.js).
 */

import { createTile } from './base.js';

/**
 * @param {object} options
 * @param {object} options.meta the registry entry (type, sizes, schema), without `render`
 * @param {{ loaded: object | null, load: () => Promise<object> }} options.part its code (core/lazy.js lazyPart)
 * @param {(module: object) => object} options.pick the widget out of the loaded part
 * @param {object} options.tile what `createTile` takes for the widget's own empty root
 * @param {(root: HTMLElement, ctx: object) => void} [options.mark] the root's own marks (data attributes)
 * @returns {object} a widget for the registry
 */
export function onDemandWidget({ meta, part, pick, tile, mark = null }) {
  return {
    ...meta,
    render(ctx) {
      if (part.loaded) return pick(part.loaded).render(ctx);
      const { root } = createTile(ctx, tile);
      mark?.(root, ctx);
      root._fitPlan = () => ({ regions: [], steps: [] });
      let real = null;
      let gone = false;
      // The newest context the board handed over while the code was on its way.
      let latest = ctx;
      root._standIn = {
        get real() { return real; },
        see(next) { latest = next; },
      };
      root._destroy = () => {
        gone = true;
        real?._destroy?.();
      };
      part.load().then((module) => {
        if (gone || !root.parentNode) return;
        real = pick(module).render(latest);
        root._face = real._face;
        root.replaceWith(real);
      }, (error) => console.error(`homeframe: the ${meta.displayName} widget could not be loaded`, error));
      return root;
    },
    update(root, ctx) {
      const standIn = root._standIn;
      if (standIn) {
        standIn.see(ctx);
        if (standIn.real) pick(part.loaded).update?.(standIn.real, ctx);
        return;
      }
      if (part.loaded) pick(part.loaded).update?.(root, ctx);
    },
  };
}
