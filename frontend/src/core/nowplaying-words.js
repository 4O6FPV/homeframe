/**
 * The words of what is playing (i18n/<tag>/nowplaying.json): the Now Playing
 * card, the classic dock and the phone's mini player all say a video with
 * them. Kept out of screens.json, which every screen loads at start (NFR-2);
 * importing this registers them, and `loadCatalogs()` fetches the screen's
 * language.
 */

import { registerCatalog, registerCatalogLoaders } from './i18n.js';
import words from '../i18n/en/nowplaying.json';

registerCatalog('en', words);
registerCatalogLoaders(import.meta.glob(['../i18n/*/nowplaying.json', '!../i18n/en/**'], { import: 'default' }));
