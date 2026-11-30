/**
 * Music — the pieces more than one part of the face draws: a result's cover
 * (or its stand-in) and the labelled section a group of results sits in.
 */

import { el, icon as iconEl } from '../../core/dom.js';
import { ICONS } from '../../core/icons.js';
import { revealWhenDecoded } from '../../core/picture-bg.js';
import { withBase } from '../../core/base.js';

/* The stand-in, for anything with no usable picture.
 *
 * A shelf of album art with grey holes in it reads as broken, and the holes are
 * permanent: some of this library has no artwork at all, and some of what it
 * has is a provider's own logo on a host the panel cannot reach. That is a
 * condition to render well, not a fault to wait on.
 *
 * So the stand-in is a coloured tile with the title's initial, and the colour
 * comes from the title itself — the same record gets the same colour on every
 * panel, every time, which makes it recognisable furniture rather than a
 * placeholder. Deterministic on purpose: a random hue per render would make the
 * shelf flicker on every repaint, which is the bug this session was about. */
function blankArt(name = '') {
  const title = String(name).trim();
  let hash = 0;
  for (let i = 0; i < title.length; i += 1) hash = (hash * 31 + title.charCodeAt(i)) % 360;
  const initial = title ? [...title][0].toUpperCase() : '';
  return el('div', {
    class: 'hd-result__art hd-result__art--blank',
    style: { '--art-hue': String(hash) },
    children: initial
      ? [el('span', { class: 'hd-result__initial', text: initial, attrs: { 'aria-hidden': 'true' } })]
      : [iconEl(ICONS.music, { size: 18 })],
  });
}

/* The cover URL, but only if it can possibly resolve.
 *
 * Music Assistant answers `image: "logo.png"` — a bare relative path — for the
 * playlists it generates itself ("500 Random tracks (from library)", "All
 * favorited tracks"). A relative URL resolves against whatever is showing it,
 * so on a panel that is the Homeframe server: `/logo.png` is a 404, and under
 * `/dashboards/` it is a 401. Both were measured. It is not artwork on a host
 * we cannot reach, it is MA's own placeholder meaning "there is no cover", and
 * the honest reading of it is no image at all.
 *
 * Absolute is the test rather than a `logo.png` string match: the rule that
 * matters is "this cannot resolve anywhere useful from here", and any relative
 * path MA invents next has the same problem. */
/* Covers come through the server at the size they are drawn (api/media/cover).
   Providers hand out 600-640 px art; forty of them decoded at once as Find
   music filled cost the kitchen wall a 90 ms GPU frame (traced 2026-10-29). */
const COVER_WIDTH = 256;

export function coverUrl(item) {
  const raw = String(item?.image ?? '').trim();
  if (!raw || !/^https?:\/\//i.test(raw)) return null;
  return withBase(`/api/media/cover?w=${COVER_WIDTH}&url=${encodeURIComponent(raw)}`);
}

export function artwork(item) {
  if (!coverUrl(item)) return blankArt(item.name);

  /* A cover that fails to load must look deliberate, not broken.
   *
   * USER-REPORTED: "on media we aren't loading all album art covers". Measured
   * on the kitchen wall: 37 covers, 29 loaded, 8 failed — some to a provider's
   * own fallback logo on a host the panel cannot reach, one to a CDN URL that
   * simply 404s. With no error path the browser draws its broken-image glyph
   * for each, which is how a shelf of album art ends up looking half-loaded.
   *
   * `item.image` comes from whatever provider indexed the track, so some of it
   * will always be dead — this is not a fault to be fixed upstream once, it is
   * a permanent condition to render well. A failed cover becomes the same
   * blank face an image-less item gets. */
  const img = el('img', {
    class: 'hd-result__art',
    attrs: { src: coverUrl(item), alt: '', loading: 'lazy', decoding: 'async' },
    on: {
      error: () => img.replaceWith(blankArt(item.name)),
    },
  });
  return revealWhenDecoded(img);
}

export function section(label, body) {
  return el('div', {
    class: 'hd-musicface__section',
    children: [el('div', { class: 'hd-musicface__label', text: label }), body],
  });
}

/** The heading on its own — the room picker's "Play in" is one too. */
export function sectionLabel(text) {
  return el('div', { class: 'hd-musicface__label', text });
}
