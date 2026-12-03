/**
 * A screen's language changed while it runs (the `language` directive,
 * backend core/directives.py): its own language chosen on its admin page, or
 * back to the house's (docs/TRANSLATING.md, "Which language on which screen").
 *
 * No reload. The new language's catalog is fetched first (core/i18n.js
 * fetches each one lazily, once), so the board is never drawn in English in
 * the new direction while it arrives; then the locale switches, which turns
 * the page's `lang` and `dir` (right to left for Arabic), and the board is
 * drawn again through the mount gate. A catalog that cannot arrive (the wall
 * is offline) does not hold the switch for long: the words are English until
 * it can, as at boot.
 *
 * The language is written into the offline cache too, so a reboot paints in
 * it before hello.
 */

import { getLocale, loadCatalogs, SOURCE_LOCALE } from '../core/i18n.js';
import { applyHouseLanguage } from '../core/locale.js';
import { FOLLOWS, screenWeather } from '../core/weather-units.js';

/** How long the switch waits on a catalog before it goes ahead in English. */
export const CATALOG_WAIT_MS = 4000;

/**
 * @param {{
 *   connection: { appearance?: object|null, rememberAppearance?: (patch: object) => void },
 *   remount: (reason: string) => void,
 *   apply?: (appearance: object) => Promise<void>,
 *   load?: (tag: string) => Promise<void>,
 *   waitMs?: number,
 * }} deps
 * @returns {(tag: string) => Promise<boolean>} resolves true when the words changed language
 */
export function createScreenLanguage({ connection, remount, apply = applyHouseLanguage, load = loadCatalogs, waitMs = CATALOG_WAIT_MS }) {
  let latest = 0;
  return async function relanguage(tag) {
    if (typeof tag !== 'string' || !tag.trim()) return false;
    const turn = ++latest;
    // "auto" (the house follows each device) has no catalog to wait for here:
    // which one it is, applyHouseLanguage decides from the device.
    if (tag !== 'auto') {
      let timer = null;
      await Promise.race([
        Promise.resolve().then(() => load(tag)).catch(() => undefined),
        new Promise((resolve) => { timer = setTimeout(resolve, waitMs); }),
      ]);
      clearTimeout(timer);
    }
    // A later change overtook this one while its catalog was on its way.
    if (turn !== latest) return false;
    const before = getLocale();
    if (connection.rememberAppearance) connection.rememberAppearance({ locale: tag });
    else connection.appearance = { ...(connection.appearance ?? {}), locale: tag };
    // The switch itself is synchronous (core/i18n.js setLocale); what it
    // returns is the catalog, which is here already or late (onWords redraws).
    Promise.resolve(apply(connection.appearance ?? { locale: tag })).catch(() => undefined);
    // Homeframe's own weather in the new language's units (#95).
    for (const [id, state] of Object.entries(connection.states ?? {})) {
      if (state?.attributes?.[FOLLOWS]) connection.states[id] = screenWeather(state);
    }
    const moved = getLocale() !== before;
    if (moved) remount('language');
    return moved;
  };
}

/** The base language of a catalog name or a tag ("ar-EG" -> "ar"; "en" is US English). */
export function languageOf(tag) {
  return String(tag || SOURCE_LOCALE).split('-')[0].toLowerCase();
}
