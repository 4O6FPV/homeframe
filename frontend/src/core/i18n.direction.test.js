/**
 * A right-to-left language that has words for the screens but none for the
 * admin: the screens mirror, the admin stays English and left to right. The
 * languages manifest is stood in for here, because the shipped catalogs have
 * no such language (Arabic has both).
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

afterEach(() => {
  vi.doUnmock('virtual:homeframe/languages');
  vi.resetModules();
  document.documentElement.removeAttribute('dir');
  document.documentElement.removeAttribute('lang');
});

async function withLanguage(info) {
  vi.resetModules();
  vi.doMock('virtual:homeframe/languages', () => ({
    default: {
      messages: { screens: 4, admin: 4 },
      languages: { 'en-US': { dir: 'ltr', screens: 4, admin: 4 }, he: { dir: 'rtl', ...info } },
    },
  }));
  return import('./i18n.js');
}

describe('a right-to-left language with screen words and no admin words', () => {
  it('keeps the admin English and left to right, and mirrors the screens', async () => {
    const i18n = await withLanguage({ screens: 3, admin: 0 });
    const root = document.documentElement;
    i18n.setSurface('admin');
    await i18n.setLocale('he');
    expect(root.getAttribute('dir')).toBe('ltr');
    expect(root.getAttribute('lang')).toBe('en');
    expect(i18n.isRtl()).toBe(false);
    i18n.setSurface('screens');
    expect(root.getAttribute('dir')).toBe('rtl');
    expect(root.getAttribute('lang')).toBe('he');
    expect(i18n.isRtl()).toBe(true);
    i18n.setSurface('admin');
    expect(root.getAttribute('dir')).toBe('ltr');
  });

  it('mirrors the admin as soon as it has some words in the language', async () => {
    const i18n = await withLanguage({ screens: 3, admin: 1 });
    i18n.setSurface('admin');
    await i18n.setLocale('he');
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');
  });
});
