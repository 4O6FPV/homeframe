import { describe, expect, it } from 'vitest';
import { isMorningFor } from './window-day.js';
import { houseWeather } from './window-glance.js';

describe("the house's own words and entities", () => {
  it('the weather is forecast_home when the house has it, else its first', () => {
    expect(houseWeather({ 'weather.forecast_home': {}, 'weather.aaa': {} })).toBe('weather.forecast_home');
    expect(houseWeather({ 'weather.pirate': {}, 'weather.met': {}, 'sun.sun': {} })).toBe('weather.met');
    expect(houseWeather({})).toBeNull();
  });

  it('the morning waits while the sleep entity says asleep or drowsy in its own words', () => {
    const seven = new Date(2026, 10, 2, 7, 0);
    const night = { night: { entity: 'input_select.bed', states: ['sleeping'], drowsy: ['winding_down'] } };
    expect(isMorningFor(night, { 'input_select.bed': { state: 'sleeping' } }, seven)).toBe(false);
    expect(isMorningFor(night, { 'input_select.bed': { state: 'winding_down' } }, seven)).toBe(false);
    expect(isMorningFor(night, { 'input_select.bed': { state: 'up' } }, seven)).toBe(true);
    // A board made before the words were the house's: asleep and drowsy, as before.
    const old = { night: { entity: 'input_select.bed', states: ['asleep'] } };
    expect(isMorningFor(old, { 'input_select.bed': { state: 'drowsy' } }, seven)).toBe(false);
  });
});
