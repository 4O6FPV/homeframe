import { afterEach, describe, expect, it, vi } from 'vitest';
import { formatDate, getLocale, registerCatalog, resolveLocale, setLocale, t } from './i18n.js';
import { formatTime, shortTime } from './format.js';
import { _resetLocale, applyHouseLanguage, distanceUnit, formatDistance, formatTemperature, pinLocale, setPersonalDevice, setPersonLocale, temperatureUnit } from './locale.js';

afterEach(() => _resetLocale());

const DEC_1 = new Date(2026, 11, 1, 15, 30);

describe('the house language (core/locale.js)', () => {
  it('is US English with US units unless chosen', () => {
    applyHouseLanguage({});
    expect(getLocale()).toBe('en-US');
    expect(temperatureUnit()).toBe('F');
    expect(distanceUnit()).toBe('mi');
    expect(formatDate(DEC_1, { weekday: 'long', month: 'long', day: 'numeric' })).toBe('Tuesday, December 1');
    expect(formatTime(DEC_1)).toMatch(/^3:30\s?PM$/);
  });

  it('British English: Celsius, kilometers, 24-hour, day before month', () => {
    applyHouseLanguage({ locale: 'en-GB', hour12: null });
    expect(getLocale()).toBe('en-GB');
    expect(formatTemperature(20)).toBe('20 °C');
    expect(formatDistance(5)).toBe('5 km');
    expect(formatDate(DEC_1, { weekday: 'long', month: 'long', day: 'numeric' })).toBe('Tuesday 1 December');
    expect(formatTime(DEC_1)).toBe('15:30');
    expect(shortTime(new Date(2026, 11, 1, 20, 0))).toBe('20:00');
  });

  it('a house setting wins over the language', () => {
    applyHouseLanguage({ locale: 'en-GB', hour12: true, temperature_unit: 'F', distance_unit: 'mi' });
    expect(formatTemperature(20)).toBe('68 °F');
    expect(formatDistance(1.609344)).toBe('1 mi');
    expect(formatTime(DEC_1)).toMatch(/^3:30\s?pm$/i);
  });

  it('auto follows the device, US English where it says nothing', () => {
    expect(resolveLocale({ house: 'auto', device: ['en-GB', 'en'] })).toBe('en-GB');
    expect(resolveLocale({ house: 'auto', device: ['de-DE'] })).toBe('de-DE');
    expect(resolveLocale({ house: 'auto', device: ['en'] })).toBe('en-US');
    expect(resolveLocale({ house: 'auto', device: [] })).toBe('en-US');
    expect(resolveLocale({ house: 'en-US', device: ['en-GB'] })).toBe('en-US');
  });

  it('a person’s own choice wins over the house', () => {
    setPersonLocale('en-GB');
    applyHouseLanguage({ locale: 'en-US' });
    expect(getLocale()).toBe('en-GB');
  });

  it('a bare language outside English is not read as the US', () => {
    pinLocale('de');
    applyHouseLanguage({});
    expect(temperatureUnit()).toBe('C');
    expect(distanceUnit()).toBe('km');
  });

  it('a wall in a US house stays US whatever its browser says; a person’s own browser does not', () => {
    const languages = vi.spyOn(navigator, 'languages', 'get').mockReturnValue(['en-GB']);
    applyHouseLanguage({ locale: 'en-US' });
    expect(getLocale()).toBe('en-US');
    setPersonalDevice(true);
    applyHouseLanguage({ locale: 'en-US' });
    expect(getLocale()).toBe('en-GB');
    setPersonLocale('en-US');
    applyHouseLanguage({ locale: 'en-US' });
    expect(getLocale()).toBe('en-US');
    languages.mockRestore();
  });

  it('a screen’s ?locale= wins over everything', () => {
    pinLocale('en-XA');
    applyHouseLanguage({ locale: 'en-GB' });
    expect(getLocale()).toBe('en-XA');
  });
});

describe('en-GB words, made from the US catalog', () => {
  it('spells the text the British way, never a placeholder or a select key', () => {
    registerCatalog('en', {
      'test.gb.color': '{color} is the {kind, select, color {color} other {center}} of {count, plural, one {# favorite} other {# favorites}}',
    });
    setLocale('en-GB');
    expect(t('test.gb.color', { color: 'Teal', kind: 'color', count: 2 })).toBe('Teal is the colour of 2 favourites');
    setLocale('en-AU');
    expect(t('test.gb.color', { color: 'Teal', kind: 'x', count: 1 })).toBe('Teal is the centre of 1 favourite');
    setLocale('en-US');
    expect(t('test.gb.color', { color: 'Teal', kind: 'x', count: 1 })).toBe('Teal is the center of 1 favorite');
  });

  it('a catalog registered as en-GB wins over the made one', () => {
    registerCatalog('en', { 'test.gb.own': 'Trash day' });
    registerCatalog('en-GB', { 'test.gb.own': 'Bin day' });
    setLocale('en-GB');
    expect(t('test.gb.own')).toBe('Bin day');
  });
});
