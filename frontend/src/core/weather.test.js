/**
 * Weather conditions — what they are called and what they look like.
 *
 * Two failures worth guarding, and both are the kind that ship because nobody
 * looks at the tile on a rainy Tuesday: a condition rendering as its database
 * key, and every condition rendering as the same cloud.
 */

import { describe, expect, it } from 'vitest';

import { CONDITION_LABELS, conditionLabel, isNightNow, weatherIcon } from './weather.js';

describe('labels', () => {
  it('writes out the tokens Home Assistant sends', () => {
    // "Partlycloudy" was on the kitchen wall for weeks. It is not a typo, it
    // is a product showing you the string it stores.
    expect(conditionLabel('partlycloudy')).toBe('Partly cloudy');
    expect(conditionLabel('lightning-rainy')).toBe('Thunderstorms');
    expect(conditionLabel('clear-night')).toBe('Clear');
    expect(conditionLabel('snowy-rainy')).toBe('Sleet');
    expect(conditionLabel('pouring')).toBe('Heavy rain');
    expect(conditionLabel('exceptional')).toBe('Severe weather');
  });

  it('covers every condition in HA\'s vocabulary', () => {
    // The set is closed and documented; a missing one falls through to the
    // token, which is the bug this file exists to fix.
    const documented = [
      'clear-night', 'cloudy', 'exceptional', 'fog', 'hail', 'lightning',
      'lightning-rainy', 'partlycloudy', 'pouring', 'rainy', 'snowy',
      'snowy-rainy', 'sunny', 'windy', 'windy-variant',
    ];
    for (const condition of documented) {
      expect(CONDITION_LABELS[condition], condition).toBeTruthy();
    }
  });

  it('calls a sunny night clear', () => {
    // HA sends `sunny` at 11pm and expects the frontend to know better.
    expect(conditionLabel('sunny')).toBe('Sunny');
    expect(conditionLabel('sunny', { isNight: true })).toBe('Clear');
  });

  it('makes an unknown token read as English rather than as a key', () => {
    expect(conditionLabel('meteor_shower')).toBe('Meteor shower');
    expect(conditionLabel('')).toBe('');
    expect(conditionLabel(undefined)).toBe('');
  });
});

describe('night', () => {
  it('believes the sun entity over the clock', () => {
    const midnight = new Date('2026-07-27T00:30:00');
    expect(isNightNow({ 'sun.sun': { state: 'above_horizon' } }, midnight)).toBe(false);

    const noon = new Date('2026-07-27T12:00:00');
    expect(isNightNow({ 'sun.sun': { state: 'below_horizon' } }, noon)).toBe(true);
  });

  it('falls back to the clock when there is no sun entity', () => {
    expect(isNightNow({}, new Date('2026-07-27T22:00:00'))).toBe(true);
    expect(isNightNow({}, new Date('2026-07-27T05:00:00'))).toBe(true);
    expect(isNightNow({}, new Date('2026-07-27T13:00:00'))).toBe(false);
  });

  it('ignores a sun entity that says something else', () => {
    expect(isNightNow({ 'sun.sun': { state: 'unavailable' } }, new Date('2026-07-27T13:00:00')))
      .toBe(false);
  });
});

describe('icons', () => {
  const parts = (condition, options) =>
    [...weatherIcon(condition, options).querySelectorAll('*')]
      .map((node) => node.getAttribute('class'))
      .filter(Boolean);

  it('draws a different thing for each kind of weather', () => {
    // One cloud for everything makes a tile readable but never glanceable, and
    // a weather widget you have to read has failed.
    expect(parts('sunny').join(' ')).toContain('hd-wx__sun');
    expect(parts('clear-night').join(' ')).toContain('hd-wx__moon');
    expect(parts('rainy').join(' ')).toContain('hd-wx__drops');
    expect(parts('lightning').join(' ')).toContain('hd-wx__bolt');
    expect(parts('fog').join(' ')).toContain('hd-wx__fog');
    expect(parts('windy').join(' ')).toContain('hd-wx__wind');
  });

  it('swaps the sun for a moon at night', () => {
    expect(parts('sunny', { isNight: true }).join(' ')).toContain('hd-wx__moon');
    expect(parts('sunny', { isNight: true }).join(' ')).not.toContain('hd-wx__sun');
    expect(parts('partlycloudy', { isNight: true }).join(' ')).toContain('hd-wx__moon');
  });

  it('leaves conditions that do not care about the time alone', () => {
    expect(parts('rainy').join(' ')).toBe(parts('rainy', { isNight: true }).join(' '));
  });

  it('gives rain and snow separate falling parts, so they can be animated', () => {
    // Drawn as elements rather than baked into one path: a flat glyph cannot
    // move, and a weather icon that never moves is the tell.
    const rain = weatherIcon('rainy');
    expect(rain.querySelectorAll('.hd-wx__drop').length).toBeGreaterThan(1);
    // Staggered, so it reads as weather rather than as synchronised dashes.
    const delays = [...rain.querySelectorAll('.hd-wx__drop')]
      .map((node) => node.getAttribute('style'));
    expect(new Set(delays).size).toBe(delays.length);
  });

  it('gives heavier rain more drops than lighter rain', () => {
    expect(weatherIcon('pouring').querySelectorAll('.hd-wx__drop').length)
      .toBeGreaterThan(weatherIcon('rainy').querySelectorAll('.hd-wx__drop').length);
  });

  it('renders something for an unknown condition rather than nothing', () => {
    const icon = weatherIcon('meteor_shower');
    expect(icon.querySelectorAll('*').length).toBeGreaterThan(0);
  });

  it('renders something with no condition at all', () => {
    expect(weatherIcon(undefined).querySelectorAll('*').length).toBeGreaterThan(0);
    expect(weatherIcon(null).querySelectorAll('*').length).toBeGreaterThan(0);
  });

  it('is hidden from screen readers, because the label beside it says it', () => {
    expect(weatherIcon('rainy').getAttribute('aria-hidden')).toBe('true');
  });

  it('takes the size it is given', () => {
    expect(weatherIcon('sunny', { size: 64 }).getAttribute('width')).toBe('64');
  });

  it('never puts a raw condition token into a class name', () => {
    // The class is used for styling, and a condition arriving from HA with a
    // quote in it would otherwise end up in a selector.
    const icon = weatherIcon('rainy"; evil');
    expect(icon.getAttribute('class')).not.toContain('"');
  });
});
