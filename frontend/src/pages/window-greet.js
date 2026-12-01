/**
 * The window's greeting (pages/window.js): "Hello Alex" and a line or two for
 * them, when Frigate recognized them at this screen (backend rules/looking.py).
 *
 * A gentle card, not the attention card: no amber, no backdrop, nothing to
 * dismiss before the screen can be used. It goes after `seconds` (8 when
 * unsaid) or at a tap; it waits behind an open sheet rather than cover it; and
 * at night it is never shown — the server does not send one then, and a
 * stray one does not light a dark face.
 */

import { firstChars } from '../core/format.js';
import { t } from '../core/i18n.js';
import { createLayer, layerOf } from '../core/layer.js';
import { el, NAME } from '../core/dom.js';
import { decodeWithin, isDecoded, noteDecoded } from '../core/picture-bg.js';
import { getSurfaceManager } from '../core/surface-manager.js';

const DEFAULT_SECONDS = 8;
const SHEET_WAIT_MS = 60_000;
/** The longest the card waits for its face to decode; past it, the initial. */
export const PHOTO_WAIT_MS = 1500;
/* Under everything a person opens (a sheet is 10): the arbiter shows it only
 * when nothing else is in front, and holds it while something is. */
export const GREET_PRIORITY = 5;

/** The greeting part of a window face: `w` is the face's shared state (pages/window.js). */
export function installGreet(w) {
  let card = null;
  let hideTimer = null;
  /** Its entry with the arbiter (core/surface-manager.js): queued, not polled. */
  let surface = null;

  function endGreet() {
    faceTicket += 1;
    clearTimeout(hideTimer);
    hideTimer = null;
    const h = surface;
    surface = null;
    h?.end();
    const leaving = card;
    card = null;
    if (!leaving) return;
    // Off through its layer (core/layer.js): faded, removed, the glass drawn again.
    (layerOf(leaving) ?? createLayer(leaving, { kind: 'greet' })).hide({ remove: true, leaveClass: 'is-leaving', maxMs: 450 });
  }

  /** `photo`: their face, an <img> already decoded, or null for the initial. */
  function build(directive, photo) {
    const name = String(directive.name ?? '').trim();
    const lines = (Array.isArray(directive.lines) ? directive.lines : [])
      .filter((line) => typeof line === 'string' && line.trim())
      .slice(0, 2);
    const initial = () => el('span', { class: 'hd-win__greet-photo is-initial', attrs: { 'aria-hidden': 'true', ...NAME }, text: firstChars(name) });
    // Its photo is decoded before the card is built (withFace); one that still
    // fails to draw gives way to the initial, not an empty circle.
    if (photo) photo.addEventListener('error', () => photo.replaceWith(initial()), { once: true });
    const face = photo ?? initial();
    return el('section', {
      class: 'hd-win__greet',
      attrs: { role: 'status', 'aria-live': 'polite' },
      children: [
        face,
        el('div', {
          class: 'hd-win__greet-text',
          children: [
            el('b', { text: name ? t('greet.hello', { name }) : t('greet.helloNobody') }),
            ...lines.map((line) => el('span', { text: line })),
          ],
        }),
      ],
    });
  }

  /** Their face, decoded before the card is shown (UI-STANDARDS MOT-9). The
   *  card rose with a bare <img> still loading: an empty gray circle, then the
   *  photo popped in a few frames to a second later (crawl GLITCH IMG-POP).
   *  Now the card waits for it (at most PHOTO_WAIT_MS, then the initial) and
   *  rises whole, the picture fading in with it. Already decoded, or where
   *  there is no decode() (tests): at once. */
  let faceTicket = 0;
  function withFace(directive, then) {
    const url = directive.photo_url;
    const ticket = ++faceTicket;
    if (!url) {
      then(null);
      return;
    }
    const img = el('img', { class: 'hd-win__greet-photo', attrs: { alt: '', decoding: 'async', src: url } });
    if (isDecoded(url) || typeof img.decode !== 'function') {
      then(img);
      return;
    }
    decodeWithin(img, PHOTO_WAIT_MS).then(() => {
      noteDecoded(url);
      if (ticket === faceTicket) then(img);
    }, () => {
      if (ticket === faceTicket) then(null);
    });
  }

  function present(directive) {
    // Ended while the face decoded (a tap, something opened): withFace never calls back.
    withFace(directive, (photo) => put(directive, photo));
  }

  function put(directive, photo) {
    if (card) {
      const leaving = card;
      card = null;
      (layerOf(leaving) ?? createLayer(leaving, { kind: 'greet' })).detach({ converge: true });
    }
    clearTimeout(hideTimer);
    card = build(directive, photo);
    card.addEventListener('click', endGreet);
    createLayer(card, { kind: 'greet', host: w.root, maxMs: 350 }).show();
    const asked = Number(directive.seconds);
    const seconds = Number.isFinite(asked) && asked > 0 ? Math.min(asked, 30) : DEFAULT_SECONDS;
    hideTimer = setTimeout(endGreet, seconds * 1000);
  }

  /** Show it now, or once what is open closes (within a minute); nothing at night. */
  function greet(directive) {
    if (w.root.classList.contains('is-night')) return;
    // The screen now has a viewer: in the morning the brief becomes theirs.
    w.refreshBrief?.();
    const manager = w.manager ?? getSurfaceManager();
    // One greeting: a newer one replaces a waiting or shown one (same key).
    surface = manager.request({
      key: 'window-greet',
      priority: GREET_PRIORITY,
      policy: 'queue',
      maxWaitMs: SHEET_WAIT_MS,
      show: () => {
        if (w.root.classList.contains('is-night')) {
          endGreet();
          return;
        }
        present(directive);
      },
      // Somebody opened something: the hello has had its moment.
      suspend: () => 'end',
      onEnd: () => {
        surface = null;
        if (card) endGreet();
      },
    });
  }

  function releaseGreet() {
    faceTicket += 1;
    const h = surface;
    surface = null;
    h?.end();
    clearTimeout(hideTimer);
    if (card) (layerOf(card) ?? createLayer(card, { kind: 'greet' })).detach({ converge: true });
    card = null;
  }

  Object.assign(w, { greet, endGreet, releaseGreet });
}
