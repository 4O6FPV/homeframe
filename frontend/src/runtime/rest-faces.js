/**
 * The rich resting faces, ambient and photos, as one chunk with their styles
 * (./screensaver.js `restFaces`): fetched after the first paint, not at start
 * (NFR-2, core/lazy.js).
 */

// The faces' own stylesheet, fetched with them: the start-up bundle carries
// neither.
import sheetUrl from './rest-faces.css?url';
import { lazySheet } from '../core/lazy.js';

export { AmbientScreen } from './ambient.js';
export { PhotoFrame } from './photoframe.js';

/** The faces' stylesheet, linked once; settles when it applies (screensaver.js waits for it). */
export const styles = () => lazySheet(sheetUrl);
