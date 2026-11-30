/**
 * The one search row, built once.
 *
 * Music and Recipes both want the same thing — a magnifier, a field, and a
 * status line under it — and both built it themselves. The component-name
 * guard caught it the moment the second one appeared: `hd-search`,
 * `hd-search__field` and `hd-search__note` claimed by two modules. That guard
 * exists because two copies of a component do not stay identical; one gets a
 * placeholder fix, or a focus ring, or a keyboard button, and the panel ends
 * up with two search boxes that are almost the same.
 *
 * So the markup lives here and both pages call it.
 */

import { el, icon as iconEl } from './dom.js';
import { ICONS } from './icons.js';

/**
 * @param {object} options
 * @param {string} options.placeholder
 * @param {string} options.label      accessible name for the field
 * @param {HTMLElement[]} [options.extras]  buttons that ride inside the row
 * @returns {{row: HTMLElement, field: HTMLInputElement, note: HTMLElement}}
 */
export function searchBox({ placeholder = 'Search', label = 'Search', extras = [] } = {}) {
  const field = el('input', {
    class: 'hd-search__field',
    attrs: {
      type: 'text',
      placeholder,
      'aria-label': label,
      autocomplete: 'off',
      spellcheck: 'false',
    },
  });
  const note = el('p', { class: 'hd-search__note', attrs: { role: 'status' } });
  const row = el('div', {
    class: 'hd-search',
    children: [iconEl(ICONS.search, { size: 20 }), field, ...extras],
  });
  return { row, field, note };
}
