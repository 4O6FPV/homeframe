/**
 * The ICU subset (core/i18n.js): values, plurals by the locale's own rules,
 * select, numbers and dates through Intl, fallbacks, the pseudo-locale, and
 * every English catalog message parsing with sane placeholders, and every
 * translated catalog (i18n/<tag>/screens.json) checked against English:
 * fetched only when its language is said, ids and placeholders English has,
 * a missing id said in English, and how much of English it covers reported.
 */
import { afterEach, describe, expect, it } from 'vitest';
import en from '../i18n/en/screens.json';
import ar from '../i18n/ar/screens.json';
import {
  catalogIds, directionOf, formatList, formatNumber, getLocale, isRtl, onLocale, onWords, parse, pseudo, pseudoRtl,
  registerCatalog, setLocale, setSurface, t,
} from './i18n.js';

/** Every translated screens catalog, by its folder's locale. */
const TRANSLATED = Object.fromEntries(
  Object.entries(import.meta.glob(['../i18n/*/screens.json', '!../i18n/en/**'], { eager: true, import: 'default' }))
    .map(([path, messages]) => [path.split('/').at(-2), /** @type {Record<string, string>} */ (messages)]),
);

afterEach(() => setLocale('en'));

describe('a translated catalog', () => {
  it('is not loaded until its language is said, then arrives', async () => {
    expect(catalogIds('ar')).toEqual([]);
    const arrived = [];
    const stop = onWords((name) => arrived.push(name));
    await setLocale('ar');
    stop();
    expect(arrived).toEqual(['ar']);
    expect(catalogIds('ar').length).toBeGreaterThan(0);
  });
});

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

describe('the translated screens catalogs', () => {
  const english = catalogIds('en').filter((id) => !id.startsWith('test.'));
  const placeholders = (message) => [...new Set([...message.matchAll(/\{(\w+)(?:,|\})/g)].map((m) => m[1]))].sort();

  it('include Arabic', () => {
    expect(Object.keys(TRANSLATED)).toContain('ar');
  });
  for (const [name, messages] of Object.entries(TRANSLATED)) {
    describe(name, () => {
      const ids = Object.keys(messages);
      it('only translates ids that exist in English', () => {
        for (const id of ids) expect(english, `${name}: ${id}`).toContain(id);
      });
      it('keeps every placeholder of the English message', () => {
        for (const id of ids) expect(placeholders(messages[id]), `${name}: ${id}`).toEqual(placeholders(en[id]));
      });
      it('parses every message, and reports how much of English it covers', async () => {
        await setLocale(name);
        for (const id of ids) expect(() => parse(messages[id]), `${name}: ${id}`).not.toThrow();
        // A new English sentence is not yet translated: it is said in English
        // until it is, so coverage is reported rather than required.
        const covered = english.filter((id) => id in messages).length;
        const missing = english.filter((id) => !(id in messages));
        console.info(`i18n ${name}: ${covered} of ${english.length} screen messages (${Math.round((100 * covered) / english.length)}%)${missing.length ? `; in English: ${missing.join(', ')}` : ''}`);
        for (const id of missing) expect(t(id, {}), `${name}: ${id}`).not.toBe(id);
      });
    });
  }
});

describe('the Arabic screens catalog', () => {
  it('says the words in Arabic when the locale is ar', async () => {
    await setLocale('ar');
    expect(t('glance.allSecure')).toBe('كل شيء مؤمَّن');
    // The page is right to left now: a Latin name is isolated in an Arabic sentence.
    const sam = '\u2068Sam\u2069';
    expect(t('phone.out', { name: 'Sam' })).toBe(`${sam} بالخارج`);
    expect(t('glance.attention', { name: 'Sam', more: 0 })).toBe(sam);
    expect(t('glance.open', { name: 'Sam' })).toBe(ar['glance.open'].replace('{name}', sam));
  });
  it('says a sentence it does not have yet in English', async () => {
    registerCatalog('en', { 'test.onlyEnglish': '{count, plural, one {One timer} other {Timers}}' });
    await setLocale('ar-EG');
    // Isolated left to right on the right-to-left page: its punctuation stays at its end.
    expect(t('test.onlyEnglish', { count: 3 })).toBe('\u2066Timers\u2069');
  });
});

describe('right to left', () => {
  it('knows a language by its direction, and a script over its language', () => {
    for (const tag of ['ar', 'ar-EG', 'ar-u-nu-arab', 'ar-u-nu-latn', 'fa-u-nu-latn', 'he', 'he-IL', 'fa', 'ur', 'az-Arab', 'ar-XB']) expect(directionOf(tag)).toBe('rtl');
    for (const tag of ['en-US', 'en-GB', 'en-XA', 'en-u-nu-arab', 'de', 'ja', 'pa-Guru', 'ks-Deva', '']) expect(directionOf(tag)).toBe('ltr');
  });

  it('marks the page root with the language and its direction', async () => {
    await setLocale('ar');
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    expect(document.documentElement.getAttribute('lang')).toBe('ar');
    expect(isRtl()).toBe(true);
    await setLocale('ar-EG-u-nu-arab');
    // The extension is for the digits: lang names the language and region alone.
    expect(document.documentElement.getAttribute('lang')).toBe('ar-EG');
    await setLocale('en-GB');
    expect(document.documentElement.getAttribute('dir')).toBe('ltr');
    expect(document.documentElement.getAttribute('lang')).toBe('en-GB');
    expect(isRtl()).toBe(false);
  });

  it('tells a listener when the locale changes, and only then', async () => {
    const heard = [];
    const stop = onLocale((tag, dir) => heard.push(`${tag} ${dir}`));
    await setLocale('ar');
    await setLocale('ar');
    await setLocale('en-US');
    stop();
    await setLocale('ar');
    expect(heard).toEqual(['ar rtl', 'en-US ltr']);
  });

  it('formats numbers as Intl does for the tag, and the digits a tag asks for', async () => {
    await setLocale('ar-u-nu-arab');
    expect(formatNumber(1234)).toBe(new Intl.NumberFormat('ar-u-nu-arab').format(1234));
    expect(formatNumber(7)).toBe('\u0667');
    await setLocale('ar-u-nu-latn');
    expect(formatNumber(7)).toBe('7');
    // The words are still Arabic's: the extension never changes the catalog.
    expect(t('glance.allSecure')).toBe(ar['glance.allSecure']);
  });

  it("leaves a surface with none of the language's words in English, left to right", async () => {
    setSurface('admin');
    try {
      // Hebrew is right to left and has no admin catalog yet.
      await setLocale('he');
      expect(document.documentElement.getAttribute('dir')).toBe('ltr');
      expect(document.documentElement.getAttribute('lang')).toBe('en');
      expect(isRtl()).toBe(false);
    } finally {
      setSurface('screens');
    }
    // The screens do have Arabic words, so they mirror as soon as it is said.
    await setLocale('ar');
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');
  });

  it('mirrors the admin once its words are translated', async () => {
    setSurface('admin');
    try {
      await setLocale('ar');
      expect(document.documentElement.getAttribute('dir')).toBe('rtl');
      expect(document.documentElement.getAttribute('lang')).toBe('ar');
      expect(isRtl()).toBe(true);
    } finally {
      setSurface('screens');
    }
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');
  });

  it('has a right-to-left pseudo-locale: the page mirrored, catalog words reversed, values readable', async () => {
    await setLocale('ar-XB');
    expect(getLocale()).toBe('ar-XB');
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    const said = t('phone.out', { name: 'Sam' });
    expect(said.startsWith('\u202E')).toBe(true);
    expect(said.endsWith('\u202C')).toBe(true);
    expect(said).toMatch(/\u2066[\u2068]?Sam[\u2069]?\u2069/);
    expect(pseudoRtl('Hi')).toBe('\u202EHi\u202C');
    // Numbers and dates as US English.
    expect(formatNumber(1234.5)).toBe('1,234.5');
  });
});
