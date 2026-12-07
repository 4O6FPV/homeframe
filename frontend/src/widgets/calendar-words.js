/**
 * The calendar's words (i18n/<tag>/calendar.json), registered once for every
 * part that speaks them: the family view (widgets/calendar-people.js), the
 * event editor (pages/window-event.js) and how a repeat is said
 * (widgets/calendar-repeat.js). Each is an on-demand chunk; this is the one
 * place the catalog is named, so whichever arrives first brings the words.
 *
 * Not in screens.json, which every screen loads at start (NFR-2).
 */

import { loadCatalogs, registerCatalog, registerCatalogLoaders } from '../core/i18n.js';
import words from '../i18n/en/calendar.json';

registerCatalog('en', words);
registerCatalogLoaders(import.meta.glob(['../i18n/*/calendar.json', '!../i18n/en/**'], { import: 'default' }));

/** The words of the language this screen speaks, fetched once (English is here already). */
export function calendarWords() {
  return loadCatalogs().catch(() => {});
}
