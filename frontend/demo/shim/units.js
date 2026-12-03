/**
 * The demo house in the visitor's units (#88). The capture is metric (demo/house.py: a
 * Home Assistant set to °C and km/h), and a US visitor read "12°" and "Wind 14 km/h". A
 * US Home Assistant would report °F and mph, so the made-up house does too wherever the
 * screen's language says so: the weather, its forecast, the thermostat and the
 * temperature sensors. The TV app's demo does the same (tv-app DemoHouse.kt `usUnits`).
 */

// Where Fahrenheit is the everyday unit (src/core/locale.js).
const FAHRENHEIT = new Set(['US', 'LR', 'MM', 'BS', 'BZ', 'KY', 'PW', 'FM', 'MH', 'PR', 'GU', 'VI', 'AS']);

/**
 * Whether the screen reads °F: the house's own unit when it sets one, else the region of
 * the language it is shown in (`?locale=`, the house's, or the device's for "auto").
 * A bare "en" is the US, as in core/locale.js.
 * @param {{ locale?: string, temperature_unit?: string }|null|undefined} appearance
 * @param {string|null} pinned  the screen's `?locale=`
 * @param {readonly string[]} device  the browser's languages
 */
export function imperial(appearance, pinned, device = []) {
  if (appearance?.temperature_unit === 'F') return true;
  if (appearance?.temperature_unit === 'C') return false;
  const house = appearance?.locale ?? 'en-US';
  const tag = pinned || (house === 'auto' ? device[0] ?? 'en-US' : house);
  const [lang, ...parts] = String(tag).split(/[-_]/);
  const region = parts.find((p) => /^[A-Za-z]{2}$/.test(p))?.toUpperCase();
  if (region) return FAHRENHEIT.has(region);
  return lang.toLowerCase() === 'en';
}

const f = (c) => Math.round((c * 9 / 5 + 32) * 10) / 10;
const mph = (kmh) => Math.round((kmh / 1.609344) * 10) / 10;
const TEMPS = ['temperature', 'apparent_temperature', 'dew_point', 'templow'];
const SET_POINTS = ['temperature', 'current_temperature', 'target_temp_low', 'target_temp_high', 'min_temp', 'max_temp'];

/** A forecast entry (or a weather's attributes) with its temperatures in °F and its wind in mph. */
export function forecastInUs(entry) {
  const out = { ...entry };
  for (const key of TEMPS) if (typeof out[key] === 'number') out[key] = f(out[key]);
  if (typeof out.wind_speed === 'number') out.wind_speed = mph(out.wind_speed);
  return out;
}

/** One entity as a US Home Assistant reports it; anything without a temperature as it was. */
export function stateInUs(state) {
  const domain = state.entity_id.split('.')[0];
  const a = state.attributes ?? {};
  if (domain === 'weather') {
    const attributes = { ...forecastInUs(a), temperature_unit: '°F', wind_speed_unit: 'mph' };
    if (typeof a.pressure === 'number') Object.assign(attributes, { pressure: Math.round(a.pressure * 2.953) / 100, pressure_unit: 'inHg' });
    return { ...state, attributes };
  }
  if (domain === 'climate') {
    const attributes = { ...a };
    for (const key of SET_POINTS) if (typeof a[key] === 'number') attributes[key] = Math.round(f(a[key]));
    if (a.target_temp_step !== undefined) attributes.target_temp_step = 1;
    return { ...state, attributes };
  }
  if (domain === 'sensor' && a.unit_of_measurement === '°C') {
    const c = Number(state.state);
    return { ...state, state: Number.isFinite(c) ? String(f(c)) : state.state, attributes: { ...a, unit_of_measurement: '°F' } };
  }
  return state;
}

/** A thermostat call made in °F, back to the house's °C (the house is kept as captured). */
export function metricSetPoints(data) {
  const out = { ...data };
  for (const key of SET_POINTS) if (typeof out[key] === 'number') out[key] = Math.round(((out[key] - 32) * 5 / 9) * 10) / 10;
  return out;
}

/** Every state of the house in US units. */
export function statesInUs(states) {
  return Object.fromEntries(Object.entries(states).map(([id, s]) => [id, stateInUs(s)]));
}
