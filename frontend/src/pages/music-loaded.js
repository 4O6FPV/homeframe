/**
 * The music page's code, as one chunk with its styles (./music-lazy.js
 * `musicPart`): the page widget and the same face opened as a detail screen.
 */

// The page's own stylesheet, fetched with it: the start-up bundle carries
// neither (NFR-2, core/lazy.js).
import sheetUrl from './music-loaded.css?url';
import { lazySheet } from '../core/lazy.js';

export { default as musicWidget } from './music.js';
export { openMusicSearch } from '../detail/music.js';

/** The page's stylesheet, linked once; settles when it applies (music-lazy.js waits for it). */
export const styles = () => lazySheet(sheetUrl);
