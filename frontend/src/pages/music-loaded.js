/**
 * The music page's code, as one chunk with its styles (./music-lazy.js
 * `musicPart`): the page widget and the same face opened as a detail screen.
 */

// The page's own stylesheet, fetched with it: the start-up bundle carries
// neither (NFR-2, core/lazy.js).
import sheetUrl from './music-loaded.css?url';
import { lazySheet } from '../core/lazy.js';
import { musicWords } from './music/words.js';

export { default as musicWidget } from './music.js';
export { openMusicSearch } from '../detail/music.js';

/**
 * The page's stylesheet, linked once, and its words in this screen's language
 * (music/words.js); settles when both are in (music-lazy.js waits for it, so
 * the page is never drawn in English first and the start-up bundle learns
 * nothing new).
 */
export const styles = () => Promise.all([lazySheet(sheetUrl), musicWords()]);
