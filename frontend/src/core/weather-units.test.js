import { afterEach, describe, expect, it } from 'vitest';
import { _resetLocale, applyHouseLanguage } from './locale.js';
import { normaliseState } from './connection.js';
import { convertItem, screenForecast, screenWeather, screenWeatherUnits } from './weather-units.js';

afterEach(() => _resetLocale());

// Homeframe's own weather fetched for a US house, units left to the language.
const US = {
  entity_id: 'weather.homeframe',
  state: 'sunny',
  attributes: {
    temperature: 68, apparent_temperature: 50, wind_speed: 10, humidity: 40,
    temperature_unit: '°F', wind_speed_unit: 'mph', precipitation_unit: 'in',
    units_follow_language: true,
    notices: [{ kind: 'gusts', day: '2026-12-03', value: 50 }, { kind: 'thunderstorm', value: null }],
  },
};

describe('the weather in this screen’s units (#95)', () => {
  it('an en-GB screen in a US house reads °C and km/h', () => {
    applyHouseLanguage({ locale: 'en-GB' });
    expect(screenWeatherUnits()).toBe('metric');
    const attrs = screenWeather(US).attributes;
    expect([attrs.temperature, attrs.apparent_temperature, attrs.wind_speed]).toEqual([20, 10, 16.1]);
    expect([attrs.temperature_unit, attrs.wind_speed_unit, attrs.precipitation_unit]).toEqual(['°C', 'km/h', 'mm']);
    expect(attrs.humidity).toBe(40);
    expect(attrs.notices[0].value).toBe(80.5);
    expect(attrs.notices[1].value).toBe(null);
    // Every state arrives through normaliseState.
    expect(normaliseState(US).attributes.temperature).toBe(20);
    // The forecast too, when the server says its units follow the language.
    const days = [{ temperature: 50, templow: 32, precipitation: 1, snowfall: 1 }];
    expect(screenForecast(days, 'imperial', true)).toEqual([
      { temperature: 10, templow: 0, precipitation: 25.4, snowfall: 2.5 },
    ]);
    expect(screenForecast(days, 'imperial', false)).toBe(days);
  });

  it('a US screen, a chosen unit, or Home Assistant’s weather: as it came', () => {
    applyHouseLanguage({ locale: 'en-US' });
    expect(screenWeather(US)).toBe(US);
    applyHouseLanguage({ locale: 'en-GB', temperature_unit: 'F' });
    expect(screenWeather(US)).toBe(US);
    applyHouseLanguage({ locale: 'en-GB' });
    const chosen = { ...US, attributes: { ...US.attributes, units_follow_language: false } };
    expect(screenWeather(chosen)).toBe(chosen);
    const ha = { state: 'sunny', attributes: { temperature: 68, temperature_unit: '°F' } };
    expect(normaliseState(ha)).toBe(ha);
  });

  it('a metric house’s weather reads °F on a US screen, and back again', () => {
    applyHouseLanguage({ locale: 'en-US' });
    const metric = convertItem(US.attributes, 'imperial', 'metric');
    const back = screenWeather({ state: 'sunny', attributes: metric });
    expect(back.attributes.temperature).toBe(68);
    expect(back.attributes.temperature_unit).toBe('°F');
  });
});
