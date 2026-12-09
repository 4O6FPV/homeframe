/**
 * The bedside's two sheets as one chunk (./window-bedside.js `bedsideSheets`):
 * the alarms with their editor, and the sleep sounds. A person opens them at
 * the bedside; the start-up bundle does not carry them (NFR-2, core/lazy.js).
 */

export { alarmsSheet } from './window-alarms.js';
export { sleepSheet } from './window-sleep.js';
