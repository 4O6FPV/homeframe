/**
 * A fraction as the theme draws it (ADMIN-UX-PLAN §16.4, the data-viz axis):
 * the tile keeps its own bar (`bars`, the default), and beside it this carries
 * the other three drawings of the same number, which the stylesheet shows one
 * of by `data-th-viz` — a ring (`rings`, parts/ring.js), the figure alone
 * (`numeric`), or the ticked dial (`dials`, parts/dial.js). Hidden on every
 * other variant and with no theme, so a board that wears none draws exactly
 * what it did.
 *
 * One helper for every tile with a level: a light group, a timer, a speaker.
 */
import { el } from '../core/dom.js';
import { Ring } from './ring.js';
import { Dial } from './dial.js';

/**
 * @param {{unit?: string, min?: string, max?: string}} [options]
 * @returns {{root: HTMLElement, set: (fraction: number|null, caption?: string) => void}}
 */
export function Measure({ unit = '%', min = '0', max = '100' } = {}) {
  const ring = Ring({ sweep: 360, start: 0, radius: 40, stroke: 9 });
  ring.root.classList.add('hd-viz__ring');
  const dial = Dial({ min, max });
  dial.root.classList.add('hd-viz__dial');
  const figure = el('span', { class: 'hd-viz__num' });
  const unitNode = el('small', { class: 'hd-viz__unit', text: unit });
  const num = el('div', { class: 'hd-viz__numeric', children: [figure, unitNode] });
  const root = el('div', { class: 'hd-viz', attrs: { 'aria-hidden': 'true' }, children: [ring.root, dial.root, num] });
  return {
    root,
    set(fraction, caption = null) {
      const known = Number.isFinite(fraction);
      ring.set(known ? fraction : null);
      dial.set(known ? fraction : null);
      const text = caption ?? (known ? String(Math.round(Math.min(1, Math.max(0, fraction)) * 100)) : '');
      ring.setCaption(text);
      figure.textContent = text;
      root.classList.toggle('is-empty', !known);
    },
  };
}
