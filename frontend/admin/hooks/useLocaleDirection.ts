/**
 * The admin's reading direction: the page's, as core/i18n.js lays it out
 * (isRtl). That is the language's ("rtl" for Arabic, Hebrew, Persian, Urdu)
 * only once the admin has words in it: a right-to-left language with no admin
 * catalog yet leaves the admin in English, left to right, and Radix must agree.
 * core/i18n.js puts `dir` and `lang` on <html> itself; this hook is for React,
 * so Radix's primitives (menus, dialogs: their arrow keys, their side) are told
 * through its DirectionProvider (main.tsx), and a component that must know
 * (a drawer's side) can ask.
 */
import { useEffect, useState } from 'react';
import { isRtl, onLocale } from '../../src/core/i18n.js';

const page = (): 'ltr' | 'rtl' => (isRtl() ? 'rtl' : 'ltr');

export function useLocaleDirection(): 'ltr' | 'rtl' {
  const [dir, setDir] = useState<'ltr' | 'rtl'>(page);
  useEffect(() => {
    setDir(page());
    const stop = onLocale(() => setDir(page()));
    return () => {
      stop();
    };
  }, []);
  return dir;
}
