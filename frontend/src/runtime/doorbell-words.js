/**
 * The doorbell's words (i18n/<tag>/doorbell.json), registered once for the
 * two parts that speak them: the ring's card (runtime/doorbell.js) and the
 * Intercom sheet's missed rings (pages/window-intercom.js). Each is an
 * on-demand chunk; whichever arrives first brings the words.
 *
 * Not in screens.json, which every screen loads at start (NFR-2).
 */

import { loadCatalogs, registerCatalog, registerCatalogLoaders } from '../core/i18n.js';
import words from '../i18n/en/doorbell.json';

registerCatalog('en', words);
registerCatalogLoaders(import.meta.glob(['../i18n/*/doorbell.json', '!../i18n/en/**'], { import: 'default' }));

/** The words of the language this screen speaks, fetched once (English is here already). */
export function doorbellWords() {
  return loadCatalogs().catch(() => {});
}
