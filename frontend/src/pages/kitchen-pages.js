/**
 * The kitchen chunk (./kitchen.js): Recipes, cook mode and Meals, loaded on
 * demand, and their stylesheet with them. Only ./kitchen.js imports this, and
 * only dynamically.
 */

import sheetUrl from './kitchen-pages.css?url';
import { lazySheet } from '../core/lazy.js';

export { recipesWidget } from './recipes.js';
export { mealsWidget } from './meals.js';
export { mealsWords } from './meals-words.js';

/** The pages' stylesheet, linked once; settles when it applies (./kitchen.js waits for it). */
export const styles = () => lazySheet(sheetUrl);
