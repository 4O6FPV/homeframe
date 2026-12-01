/**
 * The guided tour (docs/DEMO.md, "In-browser demo", "The tour"): short notes
 * that walk a first visitor through the demo, each pinned to a real element
 * of the page or of the screen in the frame (a tile, a sheet), and placed
 * again on every frame while it shows, so it never drifts from what it points
 * at when the page scrolls, resizes or the screen moves.
 *
 * On by default on a first visit; Skip or Escape ends it, and it stays ended
 * (localStorage, a convenience: a refused storage just shows it again).
 * `?tour=N` opens step N (1-based) directly, so every step has its own link.
 */

import { t } from '../words.js';

const SEEN = 'homeframe-demo-tour-seen';

export function tourSeen() {
  try {
    return localStorage.getItem(SEEN) === '1';
  } catch {
    return false;
  }
}

function markSeen() {
  try {
    localStorage.setItem(SEEN, '1');
  } catch {
    // Shown again next time.
  }
}

/**
 * `steps`: [{ id, title, body, target: () => Element | DOMRect | null, enter: async () => void }].
 * `onStep(index | null)` tells the page which step shows (for its link).
 */
export function createTour({ steps, onStep = () => {} }) {
  let index = -1;
  let raf = 0;
  let card = null;
  let ring = null;
  let lastFocus = null;
  let entering = 0;

  function build() {
    card = document.createElement('div');
    card.className = 'tour';
    card.setAttribute('role', 'dialog');
    card.setAttribute('aria-modal', 'false');
    card.setAttribute('aria-labelledby', 'tour-title');
    card.setAttribute('aria-describedby', 'tour-body');
    card.innerHTML = `<p class="tour-count" id="tour-count"></p>
      <h2 class="tour-title" id="tour-title"></h2>
      <p class="tour-body" id="tour-body"></p>
      <div class="tour-actions">
        <button type="button" class="button quiet" data-tour="skip"></button>
        <span class="tour-spacer"></span>
        <button type="button" class="button quiet" data-tour="back"></button>
        <button type="button" class="button" data-tour="next"></button>
      </div>
      <i class="tour-arrow" aria-hidden="true"></i>`;
    card.querySelector('[data-tour=skip]').textContent = t('demo.tour.skip');
    card.querySelector('[data-tour=back]').textContent = t('demo.tour.back');
    card.querySelector('[data-tour=skip]').addEventListener('click', () => stop());
    card.querySelector('[data-tour=back]').addEventListener('click', () => go(index - 1));
    card.querySelector('[data-tour=next]').addEventListener('click', () => (index >= steps.length - 1 ? stop() : go(index + 1)));
    card.addEventListener('keydown', (event) => {
      if (card?.classList.contains('is-busy')) return;
      if (event.key === 'ArrowRight' && index < steps.length - 1) go(index + 1);
      if (event.key === 'ArrowLeft' && index > 0) go(index - 1);
    });
    // Escape ends it wherever the keyboard is.
    document.addEventListener('keydown', onEscape);
    ring = document.createElement('div');
    ring.className = 'tour-ring';
    ring.setAttribute('aria-hidden', 'true');
    document.body.append(ring, card);
  }

  function onEscape(event) {
    if (event.key === 'Escape' && index >= 0) stop();
  }

  function rectOf(target) {
    if (!target) return null;
    if (typeof target.getBoundingClientRect === 'function') return target.getBoundingClientRect();
    return target;
  }

  /** Pin the card beside its target, every frame while it shows. */
  function place() {
    raf = requestAnimationFrame(place);
    const step = steps[index];
    if (!step || !card) return;
    let rect = null;
    try {
      rect = rectOf(step.target?.());
    } catch {
      rect = null;
    }
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const cw = card.offsetWidth;
    const ch = card.offsetHeight;
    const pad = 12;
    if (!rect || rect.width === 0) {
      ring.hidden = true;
      card.dataset.side = 'none';
      card.style.left = `${Math.max(pad, (vw - cw) / 2)}px`;
      card.style.top = `${Math.max(pad, vh - ch - 24)}px`;
      return;
    }
    ring.hidden = false;
    ring.style.left = `${rect.left - 6}px`;
    ring.style.top = `${rect.top - 6}px`;
    ring.style.width = `${rect.width + 12}px`;
    ring.style.height = `${rect.height + 12}px`;
    // Below, else above, else beside, else over it at the bottom.
    let side = 'below';
    let top = rect.bottom + 14;
    let left = rect.left + rect.width / 2 - cw / 2;
    if (top + ch > vh - pad) {
      side = 'above';
      top = rect.top - ch - 14;
    }
    if (top < pad) {
      side = rect.right + cw + 24 < vw ? 'right' : rect.left - cw - 24 > 0 ? 'left' : 'none';
      top = Math.min(Math.max(pad, rect.top + rect.height / 2 - ch / 2), vh - ch - pad);
      left = side === 'right' ? rect.right + 14 : side === 'left' ? rect.left - cw - 14 : (vw - cw) / 2;
      if (side === 'none') top = vh - ch - pad;
    }
    left = Math.min(Math.max(pad, left), vw - cw - pad);
    card.dataset.side = side;
    card.style.left = `${Math.round(left)}px`;
    card.style.top = `${Math.round(top)}px`;
    const arrowX = Math.min(Math.max(18, rect.left + rect.width / 2 - left), cw - 18);
    card.style.setProperty('--arrow-x', `${arrowX}px`);
  }

  async function go(next) {
    if (next < 0 || next >= steps.length) return;
    if (!card) build();
    index = next;
    const step = steps[index];
    card.querySelector('#tour-count').textContent = t('demo.tour.count', { step: index + 1, count: steps.length });
    card.querySelector('#tour-title').textContent = step.title;
    card.querySelector('#tour-body').textContent = step.body;
    card.querySelector('[data-tour=back]').hidden = index === 0;
    card.querySelector('[data-tour=next]').textContent = index >= steps.length - 1 ? t('demo.tour.done') : t('demo.tour.next');
    card.hidden = false;
    ring.hidden = false;
    document.documentElement.dataset.touring = step.id;
    onStep(index);
    cancelAnimationFrame(raf);
    place();
    const mine = ++entering;
    card.classList.add('is-busy');
    // One step at a time: Back and Next wait for this step's screen to open.
    for (const b of card.querySelectorAll('[data-tour=back], [data-tour=next]')) b.disabled = true;
    try {
      await step.enter?.();
    } catch {
      // A step whose screen did not open still shows its words.
    }
    if (mine !== entering || !card) return;
    card.classList.remove('is-busy');
    for (const b of card.querySelectorAll('[data-tour=back], [data-tour=next]')) b.disabled = false;
    card.querySelector('[data-tour=next]').focus({ preventScroll: true });
  }

  function start(at = 0) {
    lastFocus = document.activeElement;
    go(Math.min(Math.max(0, at), steps.length - 1));
  }

  function stop() {
    markSeen();
    cancelAnimationFrame(raf);
    document.removeEventListener('keydown', onEscape);
    card?.remove();
    ring?.remove();
    card = null;
    ring = null;
    index = -1;
    delete document.documentElement.dataset.touring;
    onStep(null);
    if (lastFocus && typeof lastFocus.focus === 'function') lastFocus.focus({ preventScroll: true });
  }

  return {
    start,
    stop,
    go,
    get index() {
      return index;
    },
    get active() {
      return index >= 0;
    },
  };
}
