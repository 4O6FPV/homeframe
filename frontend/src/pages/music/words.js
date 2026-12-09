/**
 * Find music's words (i18n/<tag>/music.json), registered when the page's chunk
 * loads (music-loaded.js). Not in screens.json, which every screen loads at
 * start (NFR-2).
 */

import { loadCatalogs, registerCatalog, registerCatalogLoaders } from '../../core/i18n.js';
import words from '../../i18n/en/music.json';

registerCatalog('en', words);
registerCatalogLoaders(import.meta.glob(['../../i18n/*/music.json', '!../../i18n/en/**'], { import: 'default' }));

/** The words of the language this screen speaks, fetched once (English is here already). */
export function musicWords() {
  return loadCatalogs().catch(() => {});
}
