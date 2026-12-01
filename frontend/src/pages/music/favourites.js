/**
 * Music — the left card's shortcuts: the house's playlists as one-tap starts,
 * their placeholders while the library is on its way, and the fit that grows
 * the shelf to the room it measurably has. Installed onto the face by
 * `createMusicFace`.
 */

import { NAME, el, icon as iconEl } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { coverUrl } from './parts.js';

/* One shelf tile under "Put on something else".
 *
 * USER-REPORTED, from a tablet screenshot: "500 Random tracks" and "All
 * favorited tracks" were bare color blocks with a play triangle, while the
 * SAME two playlists in the grid beside them showed their stand-in tiles with a
 * "5" and an "A". Two things made the shelf weaker than the grid:
 *
 *   1. It trusted `item.image`, and for exactly those two MA answers
 *      `logo.png` — see `coverUrl`. The grid goes through an `<img>` and falls
 *      back on error; the shelf set it as a background and a background that
 *      404s fails silently, because CSS has no error event.
 *   2. Even with no cover at all it drew only the play glyph, so a tile with no
 *      artwork was indistinguishable from a tile whose artwork was still on its
 *      way.
 *
 * So the initial is always in the tile, and a cover is *proven* before it is
 * applied: loaded through an `Image()` first, and painted only on success. The
 * decode is shared with the eventual background, so this costs a cache hit
 * rather than a second download. A cover that never arrives now leaves the same
 * stand-in the grid shows, which is what makes the two shelves agree. */
function artTile(item, index) {
  const title = String(item?.name ?? '').trim();
  const initial = title ? [...title][0].toUpperCase() : '';
  // The stand-in's letter is art, not text: the name is printed under the tile.
  // Drawn by the stylesheet (`data-initial`, media-start.css), so it is not a
  // visible word the button's name ("Play …") leaves out (WCAG 2.5.3).
  const glyph = el('span', { class: 'hd-musicstart__initial', attrs: { 'data-initial': initial, 'aria-hidden': 'true' } });
  const tile = el('span', {
    class: 'hd-musicstart__art',
    // The index picks the wash, so the five tiles are five colors and stay
    // the same five between repaints — art that shuffles on every refresh is
    // art you cannot learn.
    dataset: { wash: String(index % 5) },
    children: initial ? [glyph, iconEl(ICONS.play, { size: 20 })]
      : [iconEl(ICONS.play, { size: 20 })],
  });

  const src = coverUrl(item);
  if (src && proven.has(src)) {
    // Proven (and decoded) before: on the glass in the tile's first frame,
    // not a frame of the stand-in and then the cover.
    tile.style.backgroundImage = `url("${src}")`;
    glyph.remove();
  } else if (src) {
    const probe = new Image();
    probe.onload = () => {
      remember(src);
      tile.style.backgroundImage = `url("${src}")`;
      // The letter was the stand-in for this cover, so it goes when the cover
      // lands — leaving it would stamp an initial over real artwork.
      glyph.remove();
    };
    probe.src = src;
  }
  return tile;
}

/* Covers this page has proven (loaded once): a repaint draws them at once.
 * Capped: a library browsed all day must not grow it without end. */
const proven = new Set();
const PROVEN_CAP = 200;
function remember(src) {
  proven.add(src);
  if (proven.size > PROVEN_CAP) proven.delete(proven.values().next().value);
}

export function installFavourites(f) {
  const { heroFavs } = f;

  /* The house's playlists, as one-tap starts — as many as the shelf can hold.
   *
   * USER-REPORTED: "I can't tap any of the media on the media tab." The touch
   * stack turned out to be perfect — kernel sent one clean tap, the browser
   * fired `click` 3ms after the finger lifted — and every one of those taps
   * logged its target as `hd-musicstart`, the CONTAINER. Sampling this card on
   * a 20px grid found 92% of its area hits nothing interactive: five tiles in a
   * band at the top, and the whole body below them inert. A large dead region
   * that looks like a card reads as a broken screen, and the honest response to
   * pressing it and getting nothing is to press it again, which is exactly what
   * the input log shows.
   *
   * Five stays the DEFAULT, and deliberately: the card is an invitation, not an
   * index, and that reasoning is sound on a phone. What was wrong is that five
   * was also the answer on a 1920px wall with room for three times as many. So
   * five is what it draws until the shelf can be measured, and it grows only to
   * fill space we have proof exists. Unmeasurable — jsdom, a card mounted but
   * not laid out — keeps the old behavior exactly. */
  const INVITATION = 5;
  let favourites = [];

  function drawFavourites(count) {
    heroFavs.replaceChildren(
      ...favourites.slice(0, count).map((item, index) =>
        el('button', {
          class: 'hd-musicstart__fav',
          attrs: { type: 'button', 'data-uri': item.uri, 'aria-label': `Play ${isolate(item.name)}` },
          children: [
            artTile(item, index),
            el('span', { class: 'hd-musicstart__n', text: item.name, attrs: { ...NAME } }),
          ],
          // The tile is the row: it wears Starting…/Playing/the error itself.
          on: { click: (event) => f.play(item, event.currentTarget) },
        }),
      ),
    );
  }

  /* How many whole tiles fit, measured rather than assumed.
   *
   * A tile is drawn first and then measured, because its size comes from
   * `--hd-scale` and a flex basis that the stylesheet owns — deriving it here
   * would be a second copy of that arithmetic, wrong the first time either file
   * changed. Whole rows only: the shelf clips its overflow, and half a row of
   * sliced artwork is the look this is meant to remove.
   */
  function fitFavourites() {
    /* The placeholders are deliberately NOT fitted.
     *
     * Topping them up to the number that will eventually fit was tried and
     * measured worse: it takes the transition from three distinct pictures to
     * FIVE, because "five placeholders" and "twenty-four placeholders" are two
     * more states on the way to the answer. A person watching does not care
     * that the intermediate is the right size — they care how many times the
     * screen changes. Five stays five until the real ones arrive.
     */
    if (!favourites.length) {
      // Placeholders are never topped up (see above) — but a shelf that
      // cannot hold five must not lay the rest out past its own foot. A
      // short card (the gallery's 6x5 cell, the desk's Media tab) gets as
      // many as fit, one transition, and nothing below the fold.
      const waiting = heroFavs.querySelectorAll('.hd-musicstart__fav--waiting').length;
      const room = rawFittingCount();
      if (waiting && room && room < waiting) drawWaitingFavourites(room);
      return;
    }
    // One row that does not wrap (the face on one column) holds what it
    // holds: five there were squeezed to 38 px on a 360 px phone, their names
    // over each other (2026-11-27).
    const oneRow = getComputedStyle(heroFavs).flexWrap === 'nowrap';
    const room = oneRow ? rawFittingCount() : fittingCount();
    if (!room) return;
    // Never fewer than the invitation where the shelf wraps: a shelf briefly
    // measuring small must not take away shortcuts that were already there.
    const fits = Math.min(favourites.length, oneRow ? room : Math.max(INVITATION, room));
    if (fits !== heroFavs.childElementCount) drawFavourites(fits);
  }

  /**
   * How many whole tiles the shelf has room for, or 0 when it cannot be told.
   *
   * Split out of `fitFavourites` so the waiting tiles can be counted the same
   * way the real ones are. Two copies of this arithmetic would be wrong the
   * first time the stylesheet changed, and the placeholders would then settle
   * to a different count than the shortcuts that replace them — which is the
   * jump they exist to remove.
   */
  function fittingCount() {
    const room = rawFittingCount();
    return room ? Math.max(INVITATION, room) : 0;
  }

  /** The same measurement without the invitation's floor: what fits, even
   *  when that is fewer than five. */
  function rawFittingCount() {
    const box = heroFavs.getBoundingClientRect();
    const tile = heroFavs.firstElementChild?.getBoundingClientRect();
    if (!box.width || !box.height || !tile?.width || !tile?.height) return 0;
    const gap = Number.parseFloat(getComputedStyle(heroFavs).gap) || 0;
    const cols = Math.max(1, Math.floor((box.width + gap) / (tile.width + gap)));
    const rows = Math.max(1, Math.floor((box.height + gap) / (tile.height + gap)));
    return cols * rows;
  }

  /**
   * The shape of the shortcuts, before there are any shortcuts.
   *
   * MEASURED on the kitchen wall, capturing the panel's own compositor output:
   * a tab change to Media produced THREE distinct pictures where a clean swap
   * needs two — the page arrived completely empty at +227ms ("Start something"
   * over nothing at all) and the artwork appeared at +405ms. That 180ms of
   * empty-then-full is the "things jumping around" complaint: the screen
   * changes its mind after you have already looked at it.
   *
   * The library is a network round trip and will always be late. What it must
   * not do is let the page paint a hole first. So the grid draws placeholders
   * at the real tile size immediately, and the real ones replace them in
   * place — the layout never moves, only the contents arrive.
   *
   * `aria-hidden` and no button: these are furniture, not controls, and a
   * screen reader offering five unlabelled buttons would be worse than the
   * hole they replace.
   */
  function drawWaitingFavourites(count = INVITATION) {
    heroFavs.hidden = false;
    heroFavs.replaceChildren(
      ...Array.from({ length: count }, () =>
        el('span', {
          class: 'hd-musicstart__fav hd-musicstart__fav--waiting',
          attrs: { 'aria-hidden': 'true' },
          children: [
            el('span', { class: 'hd-musicstart__art' }),
            el('span', { class: 'hd-musicstart__n' }),
          ],
        }),
      ),
    );
  }

  function paintFavourites(items) {
    favourites = Array.isArray(items) ? items : [];
    // An empty library is a real answer and keeps its honest empty state; the
    // placeholders only stand in for "not yet".
    heroFavs.hidden = favourites.length === 0;
    drawFavourites(Math.min(favourites.length, INVITATION));
    fitFavourites();
  }

  /* Re-fit when the shelf finally has a size.
   *
   * The first paint can land before layout, and a card that measures itself
   * once keeps a number that was never true. The observer also covers the
   * profile changing under it and the dock appearing.
   */
  let favObserver = null;
  if (typeof ResizeObserver === 'function') {
    favObserver = new ResizeObserver(() => fitFavourites());
    favObserver.observe(heroFavs);
  }

  Object.assign(f, {
    drawWaitingFavourites,
    paintFavourites,
    disconnectFavourites: () => favObserver?.disconnect(),
  });
}
