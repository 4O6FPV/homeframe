/**
 * Small helpers every part of the window face shares (pages/window.js and its
 * window-*.js parts): config keys read either shape, a camera snapshot URL, the
 * TV-tile test and the icon by name.
 */

import { icon as iconEl } from '../core/dom.js';
import { ICONS } from '../core/icons.js';

/** `{ entities: [...] }`, or a bare list from before the keys were standard. */
export function idsOf(value) {
  if (Array.isArray(value)) return value;
  return value?.entities ?? (value?.entity ? [value.entity] : null);
}

/** `{ entity }`, or a bare id. */
export function idOf(value) {
  return typeof value === 'string' ? value : value?.entity ?? null;
}

/** A camera's snapshot at this fifteen-second tick: the same URL (so the same
 * cached picture) for the tile and the sheet it opens, a new one next tick. */
export function snapshotFor(frigate, camera, tick = 0) {
  const url = frigate?.snapshotUrl?.(camera);
  return url ? `${url}${url.includes('?') ? '&' : '?'}t=${tick}` : null;
}

export function isTvTile(tile) {
  return tile.kind === 'media' && /(^|_)tv(_|$)/.test(String(tile.entity ?? ''));
}

/** An icon from the runtime's own set, by name; unknown names fall back to a dot. */
export function glyph(name) {
  return iconEl(ICONS[name] ?? ICONS.sensor);
}
