/**
 * What the house is doing right now, on the glass: the voice satellite listening,
 * thinking or replying, an intercom call, a message on its way. One place for all
 * of it, so they never land on each other or on what the face shows.
 *
 * - The edge light: a thin glow along the bottom edge, the way a smart speaker
 *   lights up, readable from across the room. One state at a time, the most
 *   important wins (ringing > the doorbell > on a call > voice).
 * - The spot: the words (what was heard, the answer, who is on the line), in the
 *   free part of the face: beside the clock and its lines, below the header,
 *   above the tiles; with a sheet open, below or above it. Measured each time it
 *   shows, so every screen and orientation finds its own room. The voice pill
 *   once sat on the bedside's tiles and the call bar ran into its header chips
 *   (2026-11-04).
 *
 * Under a ringing alarm (20000) and the intercom's own ringing card, over the
 * face and its sheets.
 */

import { el } from '../core/dom.js';

/** What the face shows that the spot must never cover: its words and controls,
 *  not the containers (upright, the glance's box reaches down to the tiles). */
const OBSTACLES = [
  '.hd-win__time', '.hd-win__date', '.hd-win__lines', '.hd-win__hours', '.hd-win__alarm-row',
  '.hd-win__quiet', '.hd-win__tiles', '.hd-win__more',
];
const SHEET = '.hd-win__overlay:not(.is-parked) > .hd-win__sheet';
/** An open window sheet, for anything that must wait for one to close (reroute.js). */
export const OPEN_WINDOW_SHEET = SHEET;
const MARGIN = 16;          // CSS px kept from every edge and obstacle
const MIN_W = 280;          // narrower than this and the words wrap word by word
const EDGE = 10;            // room the edge light keeps at the very bottom
const STEP = 8;             // rows tried, nearest the middle first
const REPLACE_MS = 1000;    // re-measured while showing: a sheet opens, a tile grows

/** Light states, most important first. */
export const LIGHT_ORDER = ['ringing', 'door', 'call', 'error', 'replying', 'thinking', 'listening'];

/**
 * Where a card `w` x `h` fits on a `W` x `H` screen clear of `rects` (DOMRect-like,
 * kept MARGIN from): the row nearest the middle of the screen with a free stretch
 * wide enough, the card centered in that stretch; null if none. Pure, for the tests.
 */
export function freeSpot(W, H, rects, w, h) {
  const r = rects.filter((x) => x && x.width > 0 && x.height > 0)
    .map((x) => ({ left: x.left - MARGIN, right: x.right + MARGIN, top: x.top - MARGIN, bottom: x.bottom + MARGIN }));
  const need = Math.min(w, MIN_W);
  const rows = [];
  for (let y = MARGIN; y + h <= H - EDGE - MARGIN; y += STEP) rows.push(y);
  rows.sort((a, b) => Math.abs(a + h / 2 - H / 2) - Math.abs(b + h / 2 - H / 2));
  for (const y of rows) {
    const busy = r.filter((x) => x.top < y + h && y < x.bottom).sort((a, b) => a.left - b.left);
    let at = MARGIN;
    let best = null;
    for (const x of [...busy, { left: W - MARGIN, right: W - MARGIN }]) {
      if (x.left - at > (best ? best[1] - best[0] : 0)) best = [at, x.left];
      at = Math.max(at, x.right);
    }
    if (!best || best[1] - best[0] < need) continue;
    const cw = Math.min(w, best[1] - best[0]);
    const left = best[0] + (best[1] - best[0] - cw) / 2;
    return { left, top: y, width: cw, height: h, right: left + cw, bottom: y + h };
  }
  return null;
}

export function createPresence({ host = document.body, win = window, doc = document } = {}) {
  const light = el('div', { class: 'hd-edgelight', attrs: { 'aria-hidden': 'true' } });
  const spot = el('div', { class: 'hd-presence' });
  light.dataset.state = 'idle';
  spot.hidden = true;
  host.append(light, spot);

  const lights = new Map();   // source -> state
  const slots = [];           // { node, priority }
  let timer = null;

  function paintLight() {
    const states = [...lights.values()];
    const state = LIGHT_ORDER.find((s) => states.includes(s)) ?? 'idle';
    light.dataset.state = state;
  }

  function place() {
    if (spot.hidden) return;
    const W = win.innerWidth;
    const H = win.innerHeight;
    const visible = (sel) => [...doc.querySelectorAll(sel)].filter((node) => !node.closest('[hidden]'));
    // With a sheet open the face behind it is dimmed and out of reach: only the
    // sheet is in the way.
    const sheets = visible(SHEET);
    const rects = (sheets.length ? sheets : OBSTACLES.flatMap(visible))
      .map((node) => node.getBoundingClientRect());
    spot.style.maxWidth = `${Math.min(W - 2 * MARGIN, 560)}px`;
    const fit = () => {
      // Its own width first, measured where nothing squeezes it.
      spot.style.width = '';
      spot.style.left = '0px';
      spot.style.top = '0px';
      let w = spot.offsetWidth || 360;
      let h = spot.offsetHeight || 64;
      let box = freeSpot(W, H, rects, w, h);
      if (box && box.width < w) {
        // Narrower there, so taller: fitted again at that width.
        spot.style.width = `${Math.round(box.width)}px`;
        w = box.width;
        h = spot.offsetHeight || h;
        box = freeSpot(W, H, rects, w, h);
      }
      return { box, w, h };
    };
    spot.classList.remove('is-compact', 'is-light-only');
    let { box, w, h } = fit();
    if (!box) {
      // No room (a tall sheet open, a call and a reply on a phone): one line each.
      spot.classList.add('is-compact');
      ({ box, w, h } = fit());
    }
    if (!box && !spot.querySelector('button')) {
      // Still none, and nothing in it to press: the edge light says it alone.
      spot.classList.add('is-light-only');
      spot.dataset.placed = 'light-only';
      return;
    }
    // A call's Hang up must stay in reach: over the foot of the glass, above the light.
    const at = box ?? { left: (W - w) / 2, top: H - EDGE - MARGIN - h };
    spot.style.left = `${Math.round(at.left)}px`;
    spot.style.top = `${Math.round(at.top)}px`;
    spot.dataset.placed = box ? (spot.classList.contains('is-compact') ? 'compact' : 'free') : 'fallback';
  }

  function paintSpot() {
    const shown = slots.filter((s) => s.when(s.node)).sort((a, b) => b.priority - a.priority);
    spot.replaceChildren(...shown.map((s) => s.node));
    spot.hidden = shown.length === 0;
    clearInterval(timer);
    timer = null;
    if (!spot.hidden) {
      place();
      timer = setInterval(place, REPLACE_MS);
    }
  }

  const onResize = () => place();
  win.addEventListener('resize', onResize);

  return {
    light,
    spot,
    place,
    /** A source's light state ('idle' to let it go). */
    setLight(source, state) {
      if (!state || state === 'idle') lights.delete(source);
      else lights.set(source, state);
      paintLight();
    },
    /** Put `node` in the spot at `priority` (higher first), while `when(node)`
     *  (default: not hidden); call update() after a change. */
    add(node, priority, when = (n) => !n.hidden) {
      slots.push({ node, priority, when });
      paintSpot();
    },
    update: paintSpot,
    destroy() {
      clearInterval(timer);
      win.removeEventListener('resize', onResize);
      light.remove();
      spot.remove();
    },
  };
}
