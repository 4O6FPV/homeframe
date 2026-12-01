/**
 * The ICU subset (core/i18n.js): values, plurals by the locale's own rules,
 * select, numbers and dates through Intl, fallbacks, the pseudo-locale, and
 * every English catalog message parsing with sane placeholders.
 */
import { afterEach, describe, expect, it } from 'vitest';
import { catalogIds, formatList, formatNumber, parse, pseudo, registerCatalog, setLocale, t } from './i18n.js';

afterEach(() => setLocale('en'));

describe('the ICU subset', () => {
  registerCatalog('en', {
    'test.value': '{room} is warm',
    'test.plural': '{count, plural, =0 {No lights on} one {# light on} other {# lights on}}',
    'test.select': '{kind, select, door {Door open} window {Window open} other {Open}}',
    'test.number': 'At {level, number, percent}',
    'test.nested': '{count, plural, one {{who} has # chore} other {{who} has # chores}}',
    'test.quote': "Use '{'name'}' and it''s fine",
  });
  registerCatalog('pl', { 'test.plural': '{count, plural, one {# światło} few {# światła} many {# świateł} other {# światła}}' });

  it('puts values in, and isolates a right-to-left name', () => {
    expect(t('test.value', { room: 'Den' })).toBe('Den is warm');
    expect(t('test.value', { room: 'מטבח' })).toBe('⁨מטבח⁩ is warm');
  });
  it('picks a plural branch by exact match, then the locale’s category', () => {
    expect(t('test.plural', { count: 0 })).toBe('No lights on');
    expect(t('test.plural', { count: 1 })).toBe('1 light on');
    expect(t('test.plural', { count: 1200 })).toBe('1,200 lights on');
    setLocale('pl');
    expect(t('test.plural', { count: 3 })).toBe('3 światła');
    expect(t('test.plural', { count: 5 })).toBe('5 świateł');
  });
  it('selects, formats numbers, nests, and keeps quoted braces', () => {
    expect(t('test.select', { kind: 'window' })).toBe('Window open');
    expect(t('test.select', { kind: 'gate' })).toBe('Open');
    expect(t('test.number', { level: 0.4 })).toBe('At 40%');
    expect(t('test.nested', { count: 2, who: 'Sam' })).toBe('Sam has 2 chores');
    expect(t('test.quote')).toBe("Use {name} and it's fine");
  });
  it('falls back to the language, then English, then the id', () => {
    setLocale('pl-PL');
    expect(t('test.plural', { count: 5 })).toBe('5 świateł');
    expect(t('test.value', { room: 'Den' })).toBe('Den is warm');
    expect(t('test.nowhere')).toBe('test.nowhere');
  });
  it('formats for the locale', () => {
    registerCatalog('de', { 'test.de': 'Tür offen' });
    setLocale('de');
    expect(formatNumber(1234.5)).toBe('1.234,5');
    expect(formatList(['A', 'B', 'C'])).toBe('A, B und C');
    // No French words yet: the sentence is English, so is its list.
    setLocale('fr');
    expect(formatList(['A', 'B', 'C'])).toBe('A, B and C');
    setLocale('en');
    expect(formatList(['Alex', 'Sam'])).toBe('Alex and Sam');
    expect(formatList(['Alex', 'Sam', 'Robin'])).toBe('Alex, Sam and Robin');
  });
  it('takes an unknown locale as English, never a screen that throws', () => {
    setLocale('en_US garbage!');
    expect(t('test.plural', { count: 2 })).toBe('2 lights on');
  });
  it('refuses a plural without other', () => {
    expect(() => parse('{n, plural, one {x}}')).toThrow(/other/);
  });
});

describe('the pseudo-locale', () => {
  it('accents and pads catalog words and leaves what was put in alone', () => {
    setLocale('en-XA');
    const said = t('test.value', { room: 'Den' });
    expect(said.startsWith('[Den ')).toBe(true);
    expect(said).toMatch(/íš ŵáŕɱ ~+\]$/);
    expect(pseudo('ab')).toBe('[áƀ ~]');
    expect(said).not.toMatch(/[\uE000\uE001]/);
  });
});

describe('the English catalogs', () => {
  const ids = catalogIds('en').filter((id) => !id.startsWith('test.'));
  it('hold words', () => {
    expect(ids.length).toBeGreaterThan(15);
  });
  it('every message parses', () => {
    for (const id of ids) expect(() => t(id, {}), id).not.toThrow();
  });
});
