/**
 * Three of the house menu's sheets as one chunk (./window-menu.js
 * `menuSheetsPart`): kitchen timers, the guest Wi-Fi card and the
 * household inbox (where a house turned its wall approvals on). A person opens
 * them from the menu; the start-up bundle does not carry them (NFR-2,
 * core/lazy.js).
 */

export { timersSheet } from './window-timers.js';
export { wifiSheet } from './window-wifi.js';
export { inboxSheet, inboxWallIo } from './window-inbox.js';
