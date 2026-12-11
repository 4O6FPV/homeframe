/**
 * The window on a phone-sized glass (#89): the wall face in a pocket.
 *
 * A room's board is a wall face: the time and the day at the top, a row of
 * tiles at the foot, the whole glass and nothing past it. On a phone running
 * the tablet app (or a browser at `?as=tablet`, or a phone board with
 * `phone: false`) that face was squeezed into 412 x 915 CSS px and cut: tile
 * names mid-word with no ellipsis ("Bedroom Spea"), the people's row off the
 * right edge, and on its side the tiles below the glass with no way to them.
 *
 * Here the face gets a layout of its own, not a smaller wall's (pages/pocket.css):
 * the face scrolls, its gutters follow the glass and its safe areas, the tiles
 * are two to a row with their names on up to two lines, and on its side the
 * glance takes the left and the tiles the right. While there is more below, a
 * fade and a chevron at the foot of the glass say so.
 *
 * Decided by the glass, not by the board's profile: a board's profile is the
 * wall it was made for, and the phone shows it all the same. The sizes are
 * below every wall Homeframe draws (the desk's 1280 x 720, the bedside's
 * 1006 x 601, the tablet's 1280 x 800, an upright 1080 x 1920 monitor), so a
 * wall never matches. The phone face (window-phone.js) has its own page.
 */

import { PHONE_GLASS } from '../core/arrange.js';
import { el } from '../core/dom.js';
import { onRest } from '../core/rest.js';
import { glyph } from './window-common.js';

/** A phone upright (under 600 CSS px wide) or on its side (under 460 tall): the
 *  same glass the server is told of for the arrangement (core/arrange.js). */
export const POCKET_QUERY = PHONE_GLASS;

/**
 * Mark the face `is-pocket` while the glass is phone-sized, and keep `has-more`
 * and `at-end` on it while it can scroll (the cue at its foot). Nothing is
 * watched on a wall: one media query listener, and no observers until it matches.
 */
export function installPocket(w, win = globalThis) {
  const { root } = w;
  const query = w.phone ? null : win.matchMedia?.(POCKET_QUERY);
  if (!query) {
    w.releasePocket = () => {};
    return;
  }
  const cue = el('div', { class: 'hd-win__cue', attrs: { 'aria-hidden': 'true' }, children: [glyph('chevronDown')] });
  const check = () => {
    const more = root.scrollHeight > root.clientHeight + 2;
    root.classList.toggle('has-more', more);
    root.classList.toggle('at-end', more && root.scrollTop + root.clientHeight >= root.scrollHeight - 4);
  };
  let sizes = null;
  const on = () => {
    if (root.classList.contains('is-pocket')) return;
    root.classList.add('is-pocket');
    root.append(cue);
    root.addEventListener('scroll', check, { passive: true });
    // After layout, before paint: the face, and its parts that grow (the tiles,
    // the glance as the day's lines arrive).
    const RO = win.ResizeObserver;
    if (typeof RO === 'function') {
      sizes = new RO(check);
      sizes.observe(root);
      for (const part of root.querySelectorAll(':scope > .hd-win__top, :scope > .hd-win__tiles')) sizes.observe(part);
    }
    check();
  };
  const off = () => {
    if (!root.classList.contains('is-pocket')) return;
    root.classList.remove('is-pocket', 'has-more', 'at-end');
    root.removeEventListener('scroll', check);
    sizes?.disconnect();
    sizes = null;
    cue.remove();
    root.scrollTop = 0;
  };
  const apply = () => (query.matches ? on() : off());
  query.addEventListener?.('change', apply);
  apply();
  // Resting scrolled down, the glass showed the tiles' foot instead of the
  // clock it rests on: it goes back to the top (#90).
  const stopRest = onRest(() => {
    if (!root.classList.contains('is-pocket') || root.scrollTop <= 0) return;
    root.scrollTop = 0;
    check();
  });
  w.releasePocket = () => {
    query.removeEventListener?.('change', apply);
    stopRest();
    off();
  };
}
