/**
 * The kitchen's pages — Recipes (with cook mode) and Meals — loaded on demand.
 *
 * Both are pages a person opens (the house menu's Recipes and Meals, or a
 * board page that is nothing but one of them); most screens in a house never
 * show either. So their code is a chunk of its own (./kitchen-pages.js), out
 * of the start-up bundle (NFR-2, core/lazy.js), fetched ahead in idle time
 * after the first paint.
 *
 * What stays here is what the board needs before then: each widget's entry in
 * the registry (its name and sizes, for the builder's palette too), and a
 * stand-in for the rare page drawn before the chunk is in: the same empty
 * page-widget frame the page has, swapped for the page as soon as it is.
 * The house menu never draws a stand-in: it waits for the chunk instead
 * (`kitchen`, pages/window-open.js openKept), because a kept page is kept by
 * its node.
 */

import { createTile } from '../widgets/base.js';
import { lazyPart } from '../core/lazy.js';
import { ownsPage } from './music/model.js';

export const kitchen = lazyPart('kitchen', () => import('./kitchen-pages.js')
  // The Meals page's words with it, in this screen's language, and the pages'
  // stylesheet (kitchen-pages.css): in before the first one is drawn.
  .then(async (module) => { await Promise.all([module.mealsWords(), module.styles()]); return module; }));

export const RECIPES_WIDGET = {
  type: 'recipes',
  displayName: 'Recipes',
  category: 'system',
  description: 'Search and read the house recipe book. Fills the page when it is alone on one.',
  defaultSize: { w: 24, h: 14 },
  minSize: { w: 6, h: 6 },
  configSchema: [],
};

export const MEALS_WIDGET = {
  type: 'meals',
  displayName: 'Meals',
  category: 'system',
  description: "The week's meal plan from Mealie: tonight's dinner, plan a day, send the ingredients to the shopping list.",
  defaultSize: { w: 24, h: 14 },
  minSize: { w: 6, h: 6 },
  configSchema: [],
};

/**
 * A page widget whose code is in the kitchen chunk: the real one once it is
 * in, until then a stand-in that becomes it.
 *
 * @param {object} meta the registry entry (RECIPES_WIDGET, MEALS_WIDGET)
 * @param {(module: object) => object} pick the real widget out of the chunk
 * @param {string} hostClass the page's own class on its card
 */
function onDemandPage(meta, pick, hostClass) {
  return {
    ...meta,
    render(ctx) {
      if (kitchen.loaded) return pick(kitchen.loaded).render(ctx);
      const { root } = createTile(ctx, {
        subject: 'none',
        header: false,
        extraClass: ['hd-tile--has-controls', hostClass],
      });
      root.dataset.ownPage = ownsPage(ctx.dashboard, ctx.pageId, ctx.widgetId) ? 'true' : 'false';
      root._fitPlan = () => ({ regions: [], steps: [] });
      let real = null;
      let gone = false;
      root._destroy = () => {
        gone = true;
        real?._destroy?.();
      };
      kitchen.load().then((module) => {
        if (gone || !root.parentNode) return;
        real = pick(module).render(ctx);
        root._face = real._face;
        root.replaceWith(real);
      }, (error) => console.error(`homeframe: the ${meta.displayName} page could not be loaded`, error));
      return root;
    },
    update() {},
  };
}

export const recipesWidget = onDemandPage(RECIPES_WIDGET, (module) => module.recipesWidget, 'hd-recipeshost');
export const mealsWidget = onDemandPage(MEALS_WIDGET, (module) => module.mealsWidget, 'hd-mealshost');
