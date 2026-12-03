/**
 * Homeframe's own weather in this screen's units (#95).
 *
 * The server fetches the forecast once, in the house's units. When neither
 * the weather's place nor the house chose the units, they are left to the
 * language: the state says so (`units_follow_language`), and a screen whose
 * own language implies other units converts it here, so an en-GB screen in a
 * US house reads °C and km/h. Units the house chose are never converted, and
 * Home Assistant's own weather never carries the flag.
 *
 * The same rules as the server's (backend standalone/weather_units.py), which
 * the e-ink faces use.
 */

import { temperatureUnit } from './locale.js';

export const FOLLOWS = 'units_follow_language';

const LABELS = {
  metric: { temperature_unit: '°C', wind_speed_unit: 'km/h', precipitation_unit: 'mm' },
  imperial: { temperature_unit: '°F', wind_speed_unit: 'mph', precipitation_unit: 'in' },
};
const TEMPERATURE = ['temperature', 'templow', 'apparent_temperature', 'dew_point'];
const SPEED = ['wind_speed', 'wind_gust_speed'];
const NOTICE_FIELD = {
  gusts: 'wind_gust_speed', heavy_rain: 'precipitation', heavy_snow: 'snowfall',
  heat: 'temperature', cold: 'temperature',
};
const MPH = 1.609344;

/** This screen's weather units: its own language's, unless the house chose. */
export function screenWeatherUnits() {
  return temperatureUnit() === 'F' ? 'imperial' : 'metric';
}

/** "metric" or "imperial" from a state's unit labels, else null. */
export function unitsOf(attributes) {
  const label = attributes?.temperature_unit;
  if (label === LABELS.imperial.temperature_unit) return 'imperial';
  if (label === LABELS.metric.temperature_unit) return 'metric';
  return null;
}

const round = (value, places = 1) => {
  const f = 10 ** places;
  return Math.round(value * f) / f;
};
const num = (value) => (typeof value === 'number' && Number.isFinite(value) ? value : null);

/** One reading (an hour, a day, the current attributes) from `from` to `to` units. */
export function convertItem(item, from, to) {
  if (!item || typeof item !== 'object' || from === to || !LABELS[from] || !LABELS[to]) return item;
  const out = { ...item };
  const imperial = to === 'imperial';
  for (const key of TEMPERATURE) {
    const v = num(out[key]);
    if (v !== null) out[key] = round(imperial ? v * 9 / 5 + 32 : (v - 32) * 5 / 9);
  }
  for (const key of SPEED) {
    const v = num(out[key]);
    if (v !== null) out[key] = round(imperial ? v / MPH : v * MPH);
  }
  const rain = num(out.precipitation);
  if (rain !== null) out.precipitation = imperial ? round(rain / 25.4, 2) : round(rain * 25.4);
  const snow = num(out.snowfall);
  if (snow !== null) out.snowfall = round(imperial ? snow / 2.54 : snow * 2.54);
  if ('temperature_unit' in out) Object.assign(out, LABELS[to]);
  return out;
}

/** A forecast from `from` units in this screen's, when they follow the language. */
export function screenForecast(items, from, follows, to = screenWeatherUnits()) {
  if (!follows || !Array.isArray(items) || !LABELS[from] || from === to) return items;
  return items.map((item) => convertItem(item, from, to));
}

/** A weather state in this screen's units, when its units follow the language. */
export function screenWeather(state, to = screenWeatherUnits()) {
  const attributes = state?.attributes;
  if (!attributes?.[FOLLOWS]) return state;
  const from = unitsOf(attributes);
  if (!from || from === to) return state;
  const converted = convertItem(attributes, from, to);
  if (Array.isArray(attributes.notices)) {
    converted.notices = attributes.notices.map((notice) => {
      const field = NOTICE_FIELD[notice?.kind];
      if (!field || num(notice.value) === null) return notice;
      return { ...notice, value: convertItem({ [field]: notice.value }, from, to)[field] };
    });
  }
  return { ...state, attributes: converted };
}
