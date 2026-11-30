/**
 * The detail screen — one thing, all of its controls, nothing else.
 *
 * The third of the panel's three states. Rest is what the room lives with,
 * overview is the grid you touch, and this is where you go when the card is not
 * enough: the individual lights in a group, a colour, an effect, which rooms the
 * music is playing in.
 *
 * It is a *screen*, not a dialog. A bottom sheet is right for a quick
 * adjustment and wrong for a composition — it caps the height at half the panel
 * and puts the interesting controls under your own hand. This takes the whole
 * display, which is also what makes a 400px ring possible, and a 400px ring is
 * the difference between a control you can hit from across the kitchen and one
 * you have to lean in for.
 *
 * FR-R-5 applies as it does to every overlay: the backdrop, Escape and the back
 * button all dismiss, so nothing here can trap the panel.
 *
 * **Live state reaches an open screen.** A screen used to be a one-shot DOM
 * snapshot — progress froze at open, play/pause never flipped on external
 * change, member rows went stale. Each opener may hand `openDetail` an
 * `update(states, changedIds)` function; the runtime's states handler calls
 * `updateOpenDetails` on every batch, and the screen repaints itself from the
 * truth. Suspended parents are updated too, so backing out of a drill-down
 * never lands on a screen describing ten minutes ago.
 */

import { NAME, el } from '../core/dom.js';
import { FSI, isolate } from '../core/format.js';
import { refreshGlass } from '../core/glass.js';
import { createLayer, layerOf } from '../core/layer.js';
import { getSurfaceManager, LAYER } from '../core/surface-manager.js';
import { applyOrigin, originFrom } from './../core/motion.js';
import { pressFeedback } from '../pages/window-parts.js';
import { lockPageScroll } from '../core/scroll-lock.js';

/* The stack of screens is one surface with the arbiter (core/surface-manager.js),
 * at the `detail` priority: over the window's own pages (music mode opened from
 * the house menu covers the menu, which comes back when it closes), under
 * anything the house raises. A camera popup or an alert used to land on the
 * window's card *under* this full-screen layer, where nobody could see it; now
 * the arbiter covers the screen (hidden, inert, its board shown again) while
 * the card is up and hands it back after. */
let surface = null;
let covered = false;

function claimSurface() {
  if (surface) return;
  covered = false;
  surface = getSurfaceManager().request({
    key: 'detail',
    layer: 'detail',
    priority: LAYER.detail,
    show: () => uncoverScreen(),
    suspend: () => coverScreen(),
    resume: () => uncoverScreen(),
    // A tablet's system Back (Escape is the screen's own key handler).
    back: () => {
      closeDetail();
      return true;
    },
    depth: () => suspended.length + (openScreen ? 1 : 0),
    onEnd: () => {
      surface = null;
      closeAllDetails();
    },
  });
  if (!surface.front) coverScreen();
}

function releaseSurface() {
  const handle = surface;
  surface = null;
  covered = false;
  handle?.end();
}

function coverScreen() {
  covered = true;
  if (!openScreen) return;
  const { root } = openScreen;
  root.style.visibility = 'hidden';
  // Held through its layer (core/layer.js): inert, focus let go, and the
  // invariant knows it is out of reach on purpose.
  const layer = layerOf(root);
  if (layer) layer.hold(true);
  else root.setAttribute('inert', '');
  refreshGlass();
  const active = document.activeElement;
  if (active && root.contains(active)) active.blur?.();
  // The board is what is shown now: the card over it.
  document.documentElement.classList.remove('hd-has-detail');
}

function uncoverScreen() {
  covered = false;
  if (!openScreen) return;
  const { root } = openScreen;
  root.style.visibility = '';
  const layer = layerOf(root);
  if (layer) layer.hold(false);
  else root.removeAttribute('inert');
  document.documentElement.classList.add('hd-has-detail');
}

/** How long `hd-detail-in` may take at most before the board hides anyway. */
export const ENTER_HOLD_MS = 400;

/* The board under a screen that is fading in stays on the glass until the
 * screen is opaque: the end of its entrance animation, or ENTER_HOLD_MS. */
function holdBoardWhileEntering(root) {
  const html = document.documentElement;
  html.classList.add('hd-detail-entering');
  let timer = null;
  const done = () => {
    clearTimeout(timer);
    root.removeEventListener('animationend', onEnd);
    html.classList.remove('hd-detail-entering');
  };
  const onEnd = (event) => {
    if (event.target === root) done();
  };
  root.addEventListener('animationend', onEnd);
  timer = setTimeout(done, ENTER_HOLD_MS);
}

let openScreen = null;
/* On a phone the page under the stack holds still while any screen is up
 * (core/scroll-lock.js): a finger past the end of music mode scrolled the
 * board behind it (2026-11-28). Released when the stack is empty. */
let releasePage = null;
// Screens under the open one. Opening a detail from inside a detail (a member
// light from its group) suspends the parent here; back restores it. Without
// this, back from the drilled-in light landed on the dashboard — two levels
// up from one press.
const suspended = [];

export function isDetailOpen() {
  return openScreen !== null;
}

/* Who wants telling when a screen takes over.
 *
 * Hiding the board behind an open sheet stopped it *painting*, which is what
 * the flicker needed — but a camera tile behind the sheet kept decoding, and a
 * live video layer under a full-screen overlay is exactly what a Pi composites
 * badly. `visibility: hidden` does not stop a decoder; only the tile can.
 *
 * So the tiles are told, and each decides for itself: a camera drops its live
 * slot and comes back when the sheet closes. */
const detailListeners = new Set();

export function onDetailChange(listener) {
  detailListeners.add(listener);
  return () => detailListeners.delete(listener);
}

function announceDetail() {
  const open = isDetailOpen();
  for (const listener of detailListeners) {
    try {
      listener(open);
    } catch (error) {
      // One tile that throws must not stop the rest being told — a camera left
      // streaming because a neighbour failed is the bug this exists to fix.
      console.error('[detail] listener failed', error);
    }
  }
}

export function closeDetail() {
  if (!openScreen) return;
  const { root, onClose, keyHandler } = openScreen;
  openScreen = null;
  document.removeEventListener('keydown', keyHandler);
  // Off through its layer: removed, focus and keyboard let go, the glass drawn again.
  const layer = layerOf(root);
  if (layer) layer.detach({ converge: true });
  else {
    root.remove();
    refreshGlass();
  }
  onClose?.();
  const parent = suspended.pop();
  if (parent) {
    (layerOf(parent.root) ?? createLayer(parent.root, { kind: 'detail', host: document.body })).show({ host: document.body, instant: true });
    document.addEventListener('keydown', parent.keyHandler);
    openScreen = parent;
    if (covered) coverScreen();
    else parent.back?.focus?.({ preventScroll: true });
    surface?.update?.();
  }
  // Only once the whole stack is empty: a child closing back to its parent is
  // still a screen over the board, and un-hiding it there would put the camera
  // back underneath an overlay that is still covering it.
  if (!openScreen) {
    document.documentElement.classList.remove('hd-has-detail');
    releasePage?.();
    releasePage = null;
    announceDetail();
    releaseSurface();
  }
}

/**
 * Bring a screen already in the stack back to the front: the screens opened
 * over it close, as Back would close them. True when it is in front now.
 * A screen asked for again while buried (music mode under a screen opened
 * from it) was returned as it was, still under, and nothing happened (L7).
 */
export function raiseDetail(root) {
  if (openScreen?.root === root) return true;
  if (!suspended.some((screen) => screen.root === root)) return false;
  while (openScreen && openScreen.root !== root) closeDetail();
  return openScreen?.root === root;
}

/** Close the whole stack — for the flows that mean "leave", not "back". */
export function closeAllDetails() {
  while (openScreen) closeDetail();
}

/**
 * Close one specific screen wherever it sits in the stack.
 *
 * The topmost closes normally (restoring its parent); a suspended one is
 * lifted out quietly. This is what lets a caller that kept a handle — the
 * status strip's sheets — close *its* screen without guessing whether
 * something has stacked on top since.
 */
function closeScreen(root) {
  if (openScreen?.root === root) {
    closeDetail();
    return;
  }
  const index = suspended.findIndex((screen) => screen.root === root);
  if (index !== -1) {
    const [screen] = suspended.splice(index, 1);
    screen.onClose?.();
  }
}

/**
 * Push live state into every mounted screen — the open one and any suspended
 * parents under it. Called by the runtime on each state batch; a panel with no
 * screen open pays nothing.
 *
 * @param {object} states the full current state map
 * @param {string[]} [changed] entity ids in this batch, so a screen can skip
 *   repaints that cannot concern it
 */
export function updateOpenDetails(states, changed = []) {
  for (const screen of [...suspended, openScreen]) {
    screen?.update?.(states, changed);
  }
}

/* A screen opened over a screen is a drill-down: the one below is suspended
 * rather than destroyed, so back means back. */
function suspendOpenScreen() {
  if (!openScreen) return;
  document.removeEventListener('keydown', openScreen.keyHandler);
  // Suspended under the drill-down: out of the document, kept (its layer detached).
  const under = layerOf(openScreen.root);
  if (under) under.detach();
  else openScreen.root.remove();
  suspended.push(openScreen);
  openScreen = null;
}

/** What the Back pill says for a parent level (`''`: the top of the stack). */
function backWords(parentTitle) {
  return { label: parentTitle ? `Back to ${isolate(parentTitle)}` : 'Back', text: parentTitle || 'Back' };
}

/**
 * A screen's frame — the header (Back · name · state), the body, the corner
 * close — not yet on the glass. `openDetail` builds one and mounts it at once;
 * music mode builds its own ahead of the tap (pages/music-mode/screen.js) and
 * mounts it with `presentDetail` when the tap lands.
 *
 * @param {object} options
 * @param {string} options.title
 * @param {string} [options.subtitle]
 * @param {HTMLElement} options.body
 * @param {HTMLElement[]} [options.actions]
 * @param {string} [options.parentTitle] the level under it ('' at the top)
 */
export function buildDetailFrame({ title, subtitle = '', body, actions = [], parentTitle = '' } = {}) {
  // The level under this one names the way back: "← Kitchen Lights" from a
  // drilled-in member, "← Back" from the top of the stack (the artifact's
  // labelled pill — an icon-only chevron said nothing about *where* back led).
  const words = backWords(parentTitle);
  const backLabel = el('span', { class: 'hd-detail__back-label', text: words.text, attrs: { ...NAME } });
  const back = el('button', {
    class: 'hd-detail__back',
    attrs: { type: 'button', 'aria-label': words.label },
    children: [
      el('span', { class: 'hd-detail__back-arrow', attrs: { 'aria-hidden': 'true' }, text: '←' }),
      backLabel,
    ],
    on: { click: () => closeDetail() },
  });

  // A second, structurally independent way out (USER-REPORTED: the desk got
  // stuck on the music sheet and the light detail). The back pill lives inside
  // the header's flex flow, where a mis-scaled or overflowing body can crowd
  // it; this close pins itself to the top-right corner of the fixed screen
  // itself, so it is reachable whatever the content does. A panel must never
  // trap: Escape needs a keyboard, the backdrop needs exposed backdrop — a
  // corner control on the touch floor is the guarantee that owes nothing to
  // the body's layout. It is labelled Close and it *closes*: the whole stack,
  // back to the board. It used to perform Back while saying Close — two
  // mismatched affordances for one action — and now each control does what its
  // label claims.
  const close = el('button', {
    class: 'hd-detail__close',
    attrs: { type: 'button', 'aria-label': 'Close' },
    on: {
      click: (event) => {
        event.stopPropagation();
        closeAllDetails();
      },
    },
  });
  close.textContent = '×';

  // Always present, so a live update can give a screen a subtitle it did not
  // open with ("2 rooms" arriving when a second speaker joins). CSS removes it
  // while empty.
  const sub = el('span', { class: 'hd-detail__sub', text: subtitle });

  const header = el('div', {
    class: 'hd-detail__header',
    children: [
      el('div', {
        class: 'hd-detail__title',
        // The title is a name (its own direction), or a phrase whose names the
        // caller isolated (the screen's direction: dir=auto would take the name's).
        children: [back, el('h2', { text: title, attrs: String(title ?? '').includes(FSI) ? {} : { ...NAME } }), sub],
      }),
      actions.length ? el('div', { class: 'hd-detail__actions', children: actions }) : null,
    ],
  });

  const root = el('div', {
    class: 'hd-detail',
    attrs: { role: 'dialog', 'aria-modal': 'true', 'aria-label': title },
    children: [header, el('div', { class: 'hd-detail__body', children: [body] }), close],
    on: {
      // A drag that starts on the backdrop must not fall through to the tile
      // underneath — which is still mounted, and is still a dimmer.
      pointerdown: (event) => {
        if (event.target === root) closeDetail();
        event.stopPropagation();
      },
    },
  });

  /* Held glass is told to the screen. The detail is body-appended outside
   * `.hd-canvas`, so the renderer's `data-held` never reaches it by
   * inheritance — and the one-column composition for a phone must not depend
   * on a width query alone (a phone held sideways is still a phone). Read
   * once at open: the device class does not change under an open sheet. */
  const held = document.querySelector('.hd-canvas')?.dataset?.held;
  if (held) root.dataset.held = held;

  let parent = parentTitle;
  return {
    root,
    back,
    sub,
    title,
    /** The level under it, as the Back pill names it (written only when it changed). */
    setParentTitle(next = '') {
      if (next === parent) return;
      parent = next;
      const w = backWords(next);
      back.setAttribute('aria-label', w.label);
      backLabel.textContent = w.text;
    },
  };
}

/**
 * The frame onto the glass and into the stack: the keys, the origin, the
 * press, its layer, the board under it, the arbiter, the focus.
 * `show(root)` puts it on the glass (default: its layer's instant show, the
 * entrance its own CSS animation); `focus()` takes the focus (default: Back).
 */
function mountScreen(frame, { origin = null, update = null, onClose, show = null, focus = null } = {}) {
  const { root, back, sub, title } = frame;
  const keyHandler = (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      closeDetail();
      return;
    }
    if (event.key === 'Tab') trapTab(event, root);
  };
  document.addEventListener('keydown', keyHandler);

  // Measured before the screen is in the document: appending it does not move
  // the card, but reading a rect after a mutation is a forced reflow, and this
  // one would happen on every tap.
  applyOrigin(root, originFrom(origin));
  // A press is seen on the touch, as in the window (pages/window-parts.js):
  // `:active` alone came with the click, and Back on music mode showed nothing
  // for 240 ms after the finger landed (kitchen Pi 5, uiqa crawl 2026-11-27).
  pressFeedback(root);

  // On the glass through its layer (core/layer.js): registered with the
  // invariant; its entrance is its own CSS animation (hd-detail-in).
  if (show) show(root);
  else createLayer(root, { kind: 'detail', host: document.body, maxMs: 400 }).show({ instant: true });
  /* The board underneath stops painting while this is up.
   *
   * The detail screen is `position: fixed; inset: 0` and opaque, so the board
   * behind it is completely obscured — and on the kitchen wall it was still
   * painting a live camera stream under there. A full-screen composited layer
   * over a surface that invalidates thirty times a second is a Pi re-blending
   * the whole overlay on every frame, and the result was reported as the sheet
   * "flashing… like there is a layer competition".
   *
   * Measured before this: with the sheet open, the DOM was completely stable —
   * zero open/close transitions in eight seconds, zero mutations in five, one
   * animation with one iteration, no re-entrant gestures. A stable DOM that
   * visibly flickers is a compositing problem, not a JavaScript one, which is
   * what sent me here rather than into the gesture layer.
   *
   * A class rather than `:has()` — kiosk Chromium drops `:has()`, and the
   * board would keep painting on the wall and nowhere else, which is the
   * hardest kind of bug to be told about. */
  // From the board, the board stays painted under the screen while it fades
  // in, and hides once it is opaque (runtime/css/widgets/timer-idle.css).
  const fromBoard = !document.documentElement.classList.contains('hd-has-detail');
  if (!releasePage) releasePage = lockPageScroll(document);
  document.documentElement.classList.add('hd-has-detail');
  if (fromBoard) holdBoardWhileEntering(root);
  openScreen = { root, onClose, keyHandler, back, update, title };
  claimSurface();
  // A screen opened from a screen is one more Back (core/surface-manager.js attachBack).
  surface?.update?.();
  if (covered) coverScreen();
  announceDetail();
  // Focus the way out, not the first control. A panel that opens with a
  // brightness ring focused is one stray keypress from a dark room.
  if (focus) focus();
  else back.focus({ preventScroll: true });
  return {
    root,
    close: () => closeScreen(root),
    setSubtitle: (text) => {
      sub.textContent = text ?? '';
    },
  };
}

/**
 * @param {object} options
 * @param {string} options.title
 * @param {string} [options.subtitle]
 * @param {HTMLElement} options.body
 * @param {HTMLElement[]} [options.actions] controls for the header's right side
 * @param {HTMLElement} [options.origin] the card this was opened from, so the
 *   screen grows out of it rather than arriving from nowhere
 * @param {(states: object, changed: string[]) => void} [options.update] called
 *   with each state batch while the screen is mounted (open or suspended)
 * @param {() => void} [options.onClose]
 */
export function openDetail({
  title,
  subtitle = '',
  body,
  actions = [],
  origin = null,
  update = null,
  onClose,
} = {}) {
  const parentTitle = openScreen?.title ?? '';
  suspendOpenScreen();
  const frame = buildDetailFrame({ title, subtitle, body, actions, parentTitle });
  return mountScreen(frame, { origin, update, onClose });
}

/**
 * A frame built ahead (`buildDetailFrame`) onto the glass and into the stack,
 * as `openDetail` would have put it: its Back names the level under it now.
 * `show(root)` puts it on the glass through its own layer (music mode shows
 * the screen it built and rastered on the press: pages/music-mode/screen.js);
 * `focus()` takes the focus once it is reachable.
 */
export function presentDetail(frame, { origin = null, update = null, onClose, show = null, focus = null } = {}) {
  frame.setParentTitle(openScreen?.title ?? '');
  suspendOpenScreen();
  return mountScreen(frame, { origin, update, onClose, show, focus });
}

/* Everything a keyboard can land on inside a screen. Disabled controls and
 * the sliders that opted out (`tabindex=-1`) are skipped, the way the browser's
 * own tab order skips them. */
function focusablesIn(root) {
  return [...root.querySelectorAll(
    'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), ' +
    'textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])',
  )].filter((node) => !node.closest('[hidden]') && node.getAttribute('aria-hidden') !== 'true');
}

/**
 * Focus stays inside the open screen. A dialog the keyboard can tab out of
 * puts focus on the board underneath — mounted, invisible, and still a row
 * of dimmers. Escape and the corner close remain the ways out; Tab only
 * wraps from the last control to the first and back.
 */
function trapTab(event, root) {
  const nodes = focusablesIn(root);
  if (!nodes.length) return;
  const first = nodes[0];
  const last = nodes[nodes.length - 1];
  const active = document.activeElement;
  if (!root.contains(active)) {
    event.preventDefault();
    first.focus({ preventScroll: true });
    return;
  }
  if (event.shiftKey && active === first) {
    event.preventDefault();
    last.focus({ preventScroll: true });
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus({ preventScroll: true });
  }
}

/** A labelled block inside a detail body. */
export function detailSection(label, children) {
  return el('div', {
    class: 'hd-detail__section',
    children: [
      label ? el('div', { class: 'hd-detail__label', text: label }) : null,
      ...(Array.isArray(children) ? children : [children]),
    ],
  });
}
