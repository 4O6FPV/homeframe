/**
 * Share the shopping list (#136): what is still to buy, as plain text under
 * its aisles in the house's order, for a delivery app, a text to whoever is at
 * the store, or a note. The server groups it (`GET /api/groceries/share`,
 * backend api/groceries.py); this writes the words in the screen's language.
 *
 * A phone or a tablet opens its system share sheet; a computer, or a browser
 * with no share sheet, copies the text instead. No delivery service account
 * and no link to one: the text pastes into any of them.
 */

import { t } from '../core/i18n.js';
// The words this needs, wherever it is used (a list's sheet loads no groceries words of its own).
import './groceries-words.js';

/**
 * The list as text. `body` is the share endpoint's answer: `name` and
 * `groups` (`[{ aisle, label?, items }]`; `label` is one of the house's own
 * Mealie labels, written as Mealie has it). A list whose items are all
 * "Other" (a list nobody shops by aisle) is written without headings.
 */
export function shareText(body) {
  const groups = (body?.groups ?? []).filter((group) => group.items?.length);
  if (!groups.length) return '';
  const headed = groups.some((group) => group.aisle !== 'other' || group.label);
  const blocks = groups.map((group) => {
    const lines = group.items.map((item) => `- ${item}`);
    const heading = group.label || t(`aisle.${group.aisle}`);
    return headed ? [heading, ...lines].join('\n') : lines.join('\n');
  });
  const title = body?.name ? `${body.name}\n\n` : '';
  return `${title}${blocks.join('\n\n')}\n`;
}

/** Whether this device's share sheet is the way to hand text on: a touch
 *  screen (phone, tablet) whose browser has one. */
export function canShareSheet(nav = globalThis.navigator, win = globalThis.window) {
  if (typeof nav?.share !== 'function') return false;
  return Boolean(win?.matchMedia?.('(pointer: coarse)').matches);
}

/** The text onto the clipboard: true when it is there. */
export async function copyText(text, nav = globalThis.navigator, doc = globalThis.document) {
  try {
    if (nav?.clipboard && globalThis.isSecureContext) {
      await nav.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* the old way below */
  }
  if (!doc?.body) return false;
  const area = doc.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.style.position = 'fixed';
  area.style.opacity = '0';
  doc.body.appendChild(area);
  area.select();
  try {
    return doc.execCommand('copy');
  } catch {
    return false;
  } finally {
    area.remove();
  }
}

/**
 * Hand the text on: 'shared' (the share sheet took it), 'canceled' (the
 * person closed the sheet), 'copied', or 'failed'.
 */
export async function handOn(text, title = '', nav = globalThis.navigator, win = globalThis.window) {
  if (canShareSheet(nav, win)) {
    try {
      await nav.share({ title: title || undefined, text });
      return 'shared';
    } catch (error) {
      if (error?.name === 'AbortError') return 'canceled';
      /* a refused share falls back to copying */
    }
  }
  return (await copyText(text, nav, win?.document)) ? 'copied' : 'failed';
}

/** What to say after `handOn`, or '' for nothing (shared, or canceled). */
export function handedOnWords(result) {
  if (result === 'copied') return t('groceries.share.copied');
  if (result === 'failed') return t('groceries.share.failed');
  return '';
}
