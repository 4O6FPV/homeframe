/**
 * Two of the house menu's sheets as one chunk (./window-menu.js
 * `menuSheetsPart`): kitchen timers and the guest Wi-Fi card. A person opens
 * them from the menu; the start-up bundle does not carry them (NFR-2,
 * core/lazy.js).
 */

export { timersSheet } from './window-timers.js';
export { wifiSheet } from './window-wifi.js';
