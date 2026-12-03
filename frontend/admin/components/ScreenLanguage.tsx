/**
 * "Language on this screen": one screen's own language, or the house's
 * (docs/TRANSLATING.md, "Which language on which screen"). On a screen's page
 * and an e-ink display's settings.
 *
 * The choices are the house's (components/languages.ts): every language with
 * a catalog, how much of it is translated while it is partial, and its digits
 * where it has its own. "Use the house’s" names what the house says now, so
 * the default is never a guess.
 */

import { useEffect, useState } from 'react';

import { api } from '../api';
import { t } from '../../src/core/i18n.js';
import { LanguageHints, languageHintIds } from './HouseAppearance';
import { choiceFor, languageChoices, languageName } from './languages';
import { Select } from './ui/ad';

/** The house's language, as the "Use the house’s" entry names it; null until it is known. */
export function useHouseLanguage(): string | null {
  const [house, setHouse] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    Promise.resolve(api.getAppearance?.())
      .then((body) => { if (live && body) setHouse(body.locale ?? 'en-US'); })
      .catch(() => undefined);
    return () => { live = false; };
  }, []);
  return house;
}

/** What a language is called in a sentence ("English (US)", "العربية · Arabic"). */
export function languageLabel(tag: string | null | undefined): string {
  if (!tag || tag === 'auto') return t('admin.language.auto');
  return choiceFor(tag, 'screens')?.label ?? languageName(tag);
}

export function ScreenLanguage({ id, value, house, onChange, disabled = false }: {
  id: string;
  /** The screen's own language; null or '' for the house's. */
  value: string | null | undefined;
  /** The house's language now, when known. */
  house: string | null;
  onChange: (tag: string | null) => void;
  disabled?: boolean;
}) {
  const own = value || '';
  const choices = languageChoices('screens');
  const kept = own && !choices.some((choice) => choice.value === own) ? choiceFor(own, 'screens') : undefined;
  const hints = own ? languageHintIds(own, 'screens', id) : '';
  return (
    <>
      <Select
        id={id}
        value={own}
        disabled={disabled}
        aria-describedby={[`${id}-hint`, hints].filter(Boolean).join(' ')}
        onChange={(event) => onChange(event.target.value || null)}
      >
        <option value="">
          {house ? t('admin.screen.language.house_named', { name: languageLabel(house) }) : t('admin.screen.language.house')}
        </option>
        {choices.map((choice) => (
          <option key={choice.value} value={choice.value} dir="auto">{choice.label}</option>
        ))}
        {kept ? <option value={kept.value} dir="auto">{kept.label}</option> : null}
      </Select>
      {own ? <LanguageHints tag={own} surface="screens" id={id} /> : null}
    </>
  );
}
