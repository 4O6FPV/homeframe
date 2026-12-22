/**
 * The languages a house or a person can choose (core/i18n.js LANGUAGES, from
 * the manifest tools/i18n-languages.js makes from the catalogs), as the admin's pickers list them: each in
 * its own name and the admin's ("العربية · Arabic"), how much of it is
 * translated where it is partial, and, for a language with digits of its own,
 * a second entry that writes them ("ar-u-nu-arab": ١٢٣).
 *
 * Which digits a bare language gets is Intl's choice for it (docs/TRANSLATING.md,
 * "Digits"): Arabic reads 123 in current browsers; the second entry asks for
 * the Arabic-Indic ones whatever the browser's default.
 */
import { directionOf, formatLocale, LANGUAGES, t } from '../../src/core/i18n.js';

export interface LanguageChoice {
  value: string;
  label: string;
  dir: 'ltr' | 'rtl';
  /** 0..1 of the screens' and the admin's words translated. */
  screens: number;
  admin: number;
}

function displayName(tag: string, inLocale: string): string | undefined {
  try {
    return new Intl.DisplayNames([inLocale], { type: 'language' }).of(tag) ?? undefined;
  } catch {
    return undefined;
  }
}

/** "العربية · Arabic": the language in its own words, then in the admin's. */
export function languageName(tag: string): string {
  const own = displayName(tag, tag);
  const ours = displayName(tag, formatLocale());
  if (own && ours && own !== ours) return t('admin.language.named', { own, ours });
  return own ?? ours ?? tag;
}

/**
 * The picker's entries for `surface` (the house: its screens; a person: their
 * admin and their phone), US and British English first with their own labels.
 */
export function languageChoices(surface: 'screens' | 'admin'): LanguageChoice[] {
  const out: LanguageChoice[] = [];
  for (const language of LANGUAGES) {
    const share = surface === 'screens' ? language.screens : language.admin;
    const name = language.tag === 'en-US'
      ? t('admin.language.en_us')
      : language.tag === 'en-GB'
        ? t('admin.language.en_gb')
        : languageName(language.tag);
    const partial = share < 1 ? t('admin.language.partial', { share }) : '';
    // "中文 · machine-translated": no native speaker has read these words yet.
    const note = [language.machine ? t('admin.language.machine') : '', partial].filter(Boolean).join(' · ');
    const base = { dir: language.dir, screens: language.screens, admin: language.admin };
    out.push({ value: language.tag, label: note ? `${name} · ${note}` : name, ...base });
    if (language.digits) {
      const tag = `${language.tag}-u-nu-${language.digits}`;
      let sample = '123';
      try { sample = new Intl.NumberFormat(tag).format(123); } catch { /* the browser has no such digits */ }
      const digits = t('admin.language.digits', { name, sample });
      out.push({ value: tag, label: note ? `${digits} · ${note}` : digits, ...base });
    }
  }
  return out;
}

/** The choice for `tag`, or a stand-in for one the list does not hold (a tag from an address). */
export function choiceFor(tag: string, surface: 'screens' | 'admin'): LanguageChoice | undefined {
  return languageChoices(surface).find((choice) => choice.value === tag)
    ?? (tag && tag !== 'auto' ? { value: tag, label: languageName(tag), dir: directionOf(tag), screens: 0, admin: 0 } : undefined);
}
