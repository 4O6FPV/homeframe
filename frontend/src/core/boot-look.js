/**
 * What the page shell paints before any app code runs (backend
 * homeframe/pages/wall-boot.js): the palette and whether the board was at
 * night when it was last drawn, remembered per board path. A reload at night
 * (every deploy, every reconnect remount) otherwise painted the light theme's
 * ground (`--hd-bg`, the Pi reports `prefers-color-scheme: light`) or the
 * day's photo at full strength in a dark bedroom until the bundle ran and the
 * photo decoded. Written only when it changes; storage may be missing.
 */

export const BOOT_LOOK_PREFIX = 'hd-boot-look:';

let cached = null;
let storageFor = () => globalThis.localStorage;

function key() {
  return `${BOOT_LOOK_PREFIX}${globalThis.location?.pathname ?? ''}`;
}

/** Merge `patch` ({ theme, night: boolean, rest: 'dark'|'lit'|null }) into the remembered look. */
export function rememberBootLook(patch) {
  try {
    const store = storageFor();
    if (!store) return;
    cached ??= JSON.parse(store.getItem(key()) ?? 'null') ?? {};
    const next = { ...cached, ...patch };
    if (next.theme === cached.theme && next.night === cached.night && next.rest === cached.rest) return;
    cached = next;
    store.setItem(key(), JSON.stringify(next));
  } catch {
    // No storage: the shell paints the dark default.
  }
}

/** For tests: start clean, optionally on a storage of their own (jsdom's
 *  localStorage queues a storage event on a timer, which a test counting the
 *  saver's own timers would see). */
export function _resetBootLook({ storage } = {}) {
  cached = null;
  storageFor = storage === undefined ? () => globalThis.localStorage : () => storage;
}
