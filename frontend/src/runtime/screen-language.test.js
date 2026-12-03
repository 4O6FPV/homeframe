/**
 * A screen's language switched while it runs (runtime/screen-language.js):
 * the catalog fetched first, then the words, `lang` and `dir` switched in
 * place, one redraw, and the choice kept in the offline cache. No reload.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { formatNumber, getLocale, loadCatalogs, t } from '../core/i18n.js';
import { _resetLocale } from '../core/locale.js';
import { PanelConnection } from '../core/connection.js';
import { createScreenLanguage, languageOf } from './screen-language.js';

afterEach(() => {
  _resetLocale();
  vi.useRealTimers();
});

function screen({ load = loadCatalogs, waitMs } = {}) {
  const remount = vi.fn();
  const connection = { appearance: { locale: 'en-US', hour12: null }, rememberAppearance: vi.fn(function (patch) { this.appearance = { ...this.appearance, ...patch }; }) };
  const order = [];
  const loading = vi.fn((tag) => { order.push(['load', tag, getLocale()]); return load(tag); });
  const relanguage = createScreenLanguage({ connection, remount, load: loading, ...(waitMs ? { waitMs } : {}) });
  return { relanguage, remount, connection, loading, order };
}

describe('switching a running screen’s language', () => {
  it('fetches the catalog first, then turns the words and the direction, and redraws once', async () => {
    const { relanguage, remount, connection, loading, order } = screen();
    const root = document.documentElement;
    expect(root.getAttribute('dir')).not.toBe('rtl');

    expect(await relanguage('ar')).toBe(true);

    // The catalog was asked for while the screen still spoke English.
    expect(loading).toHaveBeenCalledWith('ar');
    expect(order[0]).toEqual(['load', 'ar', 'en-US']);
    expect(getLocale()).toBe('ar');
    expect(root.getAttribute('dir')).toBe('rtl');
    expect(root.getAttribute('lang')).toBe('ar');
    // Its words are Arabic now, not English waiting on a fetch.
    expect(t('window.note.notAllowed')).toBe('لا يمكن لهذه الشاشة التحكم في ذلك');
    expect(remount).toHaveBeenCalledTimes(1);
    expect(remount).toHaveBeenCalledWith('language');
    // Kept for the next boot's first paint; the rest of the appearance stays.
    expect(connection.rememberAppearance).toHaveBeenCalledWith({ locale: 'ar' });
    expect(connection.appearance).toEqual({ locale: 'ar', hour12: null });
  });

  it('goes back to the house’s left to right, and a choice that changes nothing redraws nothing', async () => {
    const { relanguage, remount } = screen();
    await relanguage('ar-u-nu-arab');
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    // Arabic-Indic digits in what it formats; the words are Arabic's catalog.
    expect(formatNumber(123)).toBe('١٢٣');
    expect(t('window.note.notAllowed')).toBe('لا يمكن لهذه الشاشة التحكم في ذلك');

    expect(await relanguage('en-US')).toBe(true);
    expect(document.documentElement.getAttribute('dir')).toBe('ltr');
    expect(document.documentElement.getAttribute('lang')).toBe('en-US');
    expect(remount).toHaveBeenCalledTimes(2);

    expect(await relanguage('en-US')).toBe(false);
    expect(remount).toHaveBeenCalledTimes(2);
    // Nonsense is no change at all.
    expect(await relanguage('')).toBe(false);
    expect(await relanguage(undefined)).toBe(false);
    expect(remount).toHaveBeenCalledTimes(2);
  });

  it('does not wait long on a catalog that cannot arrive: the words are English until it can', async () => {
    const { relanguage, remount } = screen({ load: () => new Promise(() => {}), waitMs: 20 });
    expect(await relanguage('ar')).toBe(true);
    expect(getLocale()).toBe('ar');
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    expect(remount).toHaveBeenCalledTimes(1);
  });

  it('lets the last of two quick changes win', async () => {
    let release;
    const slow = new Promise((resolve) => { release = resolve; });
    const loads = { ar: () => slow, 'en-GB': () => Promise.resolve() };
    const { relanguage, remount } = screen({ load: (tag) => loads[tag]?.() });
    const first = relanguage('ar');
    const second = relanguage('en-GB');
    expect(await second).toBe(true);
    release();
    expect(await first).toBe(false);
    expect(getLocale()).toBe('en-GB');
    expect(document.documentElement.getAttribute('dir')).toBe('ltr');
    expect(remount).toHaveBeenCalledTimes(1);
  });

  it('follows the device where the house is “each device’s own”', async () => {
    const { relanguage, loading } = screen();
    await relanguage('ar');
    await relanguage('auto');
    // Nothing to fetch ahead: the device decides which catalog it is.
    expect(loading).toHaveBeenCalledTimes(1);
    expect(document.documentElement.getAttribute('dir')).toBe('ltr');
  });
});

describe('the offline cache', () => {
  it('keeps the new language for the next boot', () => {
    const map = new Map();
    const storage = { getItem: (k) => map.get(k) ?? null, setItem: (k, v) => map.set(k, String(v)) };
    const connection = new PanelConnection({ dashboardId: 'guest', storage });
    connection.dashboard = { id: 'guest', name: 'Guest room', pages: [] };
    connection.appearance = { locale: 'en-US', hour12: true };
    connection.rememberAppearance({ locale: 'ar' });
    const again = new PanelConnection({ dashboardId: 'guest', storage });
    expect(again.loadCache()).toBe(true);
    expect(again.appearance).toEqual({ locale: 'ar', hour12: true });
  });
});

describe('languageOf', () => {
  it('is the base language', () => {
    expect(languageOf('ar-EG')).toBe('ar');
    expect(languageOf('en')).toBe('en');
    expect(languageOf(null)).toBe('en');
  });
});
