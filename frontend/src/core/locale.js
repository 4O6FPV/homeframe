/**
 * The house's language and units on a screen or in the admin (docs/TRANSLATING.md).
 *
 * One call when the house's appearance arrives: the language words are said
 * in (core/i18n.js), the clock (core/format.js), and the units for what
 * Homeframe reports itself. Home Assistant's own values keep Home Assistant's
 * unit; these are only for what Homeframe chooses (its own weather, a
 * tablet's battery temperature, a distance it works out).
 *
 * Defaults are US: English (US), Fahrenheit, miles, 12-hour clocks, "Monday,
 * December 1". A house set to "auto" follows each device's language, so a
 * browser in en-GB (or de-DE) gets its own spelling, dates and units. A
 * person's own device (the admin) asking for British English gets it even in
 * a US house, until they choose under Account; a wall never does, because a
 * Pi's browser says en-GB out of the box.
 */

import { deviceLocales, formatLocale, isBritish, resolveLocale, setLocale } from './i18n.js';
import { setClockFormat } from './format.js';

let pinned = null; // `?locale=` in a screen's address wins over the house
let person = null; // the signed-in person's own choice
let personal = false; // a person's own device (the admin), not a wall
let units = { temperature: 'auto', distance: 'auto' };

// Where Fahrenheit is the everyday unit; and where miles are (UK roads aside:
// British English reads kilometers unless the house says otherwise).
const FAHRENHEIT = new Set(['US', 'LR', 'MM', 'BS', 'BZ', 'KY', 'PW', 'FM', 'MH', 'PR', 'GU', 'VI', 'AS']);
const MILES = new Set(['US', 'LR', 'MM', 'PR', 'GU', 'VI', 'AS']);

/**
 * Say words in `tag` whatever the house chooses (a screen's `?locale=`).
 * Resolves when that language's catalog has arrived (core/i18n.js).
 *
 * @returns {Promise<void>}
 */
export function pinLocale(tag) {
  pinned = tag || null;
  return pinned ? setLocale(pinned) : Promise.resolve();
}

/** The signed-in person's own language (their account), or null for the house's. */
export function setPersonLocale(tag) {
  person = tag || null;
}

/** This is a person's own device (the admin): their browser's British English counts. */
export function setPersonalDevice(yes = true) {
  personal = Boolean(yes);
}

/**
 * Apply the house's appearance record: its language (`locale`), its clock
 * (`hour12`, null = the language's) and its units.
 *
 * Resolves when the language's own catalog, if it has one, has arrived: a
 * language other than English is fetched the first time it is said.
 *
 * @param {{ locale?: string, hour12?: boolean|null, temperature_unit?: string, distance_unit?: string }|null|undefined} appearance
 * @returns {Promise<void>}
 */
export function applyHouseLanguage(appearance) {
  let words = Promise.resolve();
  if (!pinned) {
    const device = deviceLocales();
    // A record from a server older than the setting is US English.
    const house = appearance?.locale ?? 'en-US';
    const own = person ?? (personal && house !== 'auto' && isBritish(device[0]) ? device[0] : null);
    words = setLocale(resolveLocale({ person: own, house, device }));
  }
  setClockFormat({ hour12: appearance?.hour12 });
  units = {
    temperature: appearance?.temperature_unit ?? 'auto',
    distance: appearance?.distance_unit ?? 'auto',
  };
  return words;
}

/** The locale's region; a bare "en" is the US, a bare "de" is not. */
function region() {
  const [lang, ...parts] = formatLocale().split('-');
  const found = parts.find((part) => /^[A-Za-z]{2}$/.test(part))?.toUpperCase();
  if (found) return found;
  return lang.toLowerCase() === 'en' ? null : 'XX';
}

/** "F" or "C", for a temperature Homeframe reports itself. */
export function temperatureUnit() {
  if (units.temperature === 'F' || units.temperature === 'C') return units.temperature;
  const r = region();
  return r === null || FAHRENHEIT.has(r) ? 'F' : 'C';
}

/** "mi" or "km", for a distance Homeframe writes itself. */
export function distanceUnit() {
  if (units.distance === 'mi' || units.distance === 'km') return units.distance;
  const r = region();
  return r === null || MILES.has(r) ? 'mi' : 'km';
}

/** "98.6 °F": a Celsius reading in the house's unit. */
export function formatTemperature(celsius, { digits = 0 } = {}) {
  const c = Number(celsius);
  if (!Number.isFinite(c)) return '';
  const unit = temperatureUnit();
  const value = unit === 'F' ? c * 9 / 5 + 32 : c;
  const text = new Intl.NumberFormat(formatLocale(), { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(value);
  return `${text} °${unit}`;
}

/** "3.1 mi": a distance in kilometers in the house's unit. */
export function formatDistance(km, { digits = 1 } = {}) {
  const k = Number(km);
  if (!Number.isFinite(k)) return '';
  const unit = distanceUnit();
  const value = unit === 'mi' ? k / 1.609344 : k;
  const text = new Intl.NumberFormat(formatLocale(), { maximumFractionDigits: digits }).format(value);
  return `${text} ${unit}`;
}

/** For tests: back to a house with no settings. */
export function _resetLocale() {
  pinned = null;
  person = null;
  personal = false;
  units = { temperature: 'auto', distance: 'auto' };
  setLocale('en-US');
  setClockFormat({ hour12: true });
}
