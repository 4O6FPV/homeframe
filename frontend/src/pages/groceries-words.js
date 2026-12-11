/**
 * The grocery review sheet's words (i18n/<tag>/groceries.json), registered
 * when the sheet's chunk loads. Not in screens.json, which every screen loads
 * at start (NFR-2); the aisles' names are there, for the list views.
 */

import { loadCatalogs, registerCatalog, registerCatalogLoaders } from '../core/i18n.js';
import words from '../i18n/en/groceries.json';

registerCatalog('en', words);
registerCatalogLoaders(import.meta.glob(['../i18n/*/groceries.json', '!../i18n/en/**'], { import: 'default' }));

/** The words of the language this screen speaks, fetched once (English is here already). */
export function groceriesWords() {
  return loadCatalogs().catch(() => {});
}
