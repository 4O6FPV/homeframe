/**
 * Money as a person writes it, for the allowance wallets (#136).
 *
 * The server keeps every amount as a whole number of the currency's smallest
 * unit (cents; yen have none, dinars have three places), so no sum ever
 * rounds. Only here, at the glass, does it become "$4.50": in the screen's own
 * locale and the house's currency.
 */

import { formatLocale } from './i18n.js';

/** How many decimal places the currency has: 2 for dollars, 0 for yen. */
export function minorDigits(currency) {
  try {
    return new Intl.NumberFormat('en', { style: 'currency', currency }).resolvedOptions().maximumFractionDigits ?? 2;
  } catch {
    return 2;
  }
}

/** 450, 'USD' → "$4.50". A code Intl does not know is written after the number. */
export function formatMoney(minor, currency, locale = formatLocale()) {
  const digits = minorDigits(currency);
  const amount = (Number(minor) || 0) / 10 ** digits;
  try {
    return new Intl.NumberFormat(locale, { style: 'currency', currency }).format(amount);
  } catch {
    return `${amount.toFixed(digits)} ${currency}`;
  }
}

/** "4.50" (or "4,50") → 450; null when it is not a number. */
export function toMinor(text, currency) {
  const typed = String(text ?? '').trim().replace(',', '.');
  if (!typed || !Number.isFinite(Number(typed))) return null;
  return Math.round(Number(typed) * 10 ** minorDigits(currency));
}

/** 450 → "4.50": what goes back into a field for editing. */
export function fromMinor(minor, currency) {
  const digits = minorDigits(currency);
  return ((Number(minor) || 0) / 10 ** digits).toFixed(digits);
}
