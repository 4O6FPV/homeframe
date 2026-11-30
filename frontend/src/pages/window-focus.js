/**
 * The keyboard in the window (WCAG 2.4.3, 2.4.7; tools/uiqa/crawl/a11y.py
 * FOCUS): a switch, a keyboard on the desk, a remote's arrows turned into
 * keys all move the focus, and a sheet over the board has to keep it.
 *
 * The board under a sheet stays in the document and in reach of a key: it is
 * not made `inert`, because lifting `inert` restyles the whole page (core/
 * layer.js) and a sheet opens on every tap. So the window holds the focus
 * itself, at no cost to a finger:
 *
 *   - Tab and Shift+Tab go round the top layer (the top sheet, page or alert
 *     card): from its last control to its first and back, and from anywhere
 *     outside it (the board under it, the page) into it. The detail screen
 *     keeps its own (detail/screen.js trapTab); the on-screen keys are the
 *     field's (core/keyboard.js).
 *   - Opened with a key, a layer takes the focus once it is in reach: where it
 *     was when this layer was last left (a page come back to by Back), else
 *     its Back, else its Close (never a field: that brings the keys up, and
 *     never a level: one stray key from a dark room). Closed with a key, the
 *     focus goes back to the control that opened the first layer.
 *   - Opened with a finger, nothing moves: the touch path is not touched.
 *   - The alert card (window-attention.js) is the exception: an alertdialog,
 *     it takes the focus when it comes on the glass, however the last thing
 *     was done, so a screen reader reads it then. The card itself takes it,
 *     never a control (a stray key presses nothing), and when it goes the
 *     focus goes back where it was. Not while the on-screen keys are up: a
 *     finger typing into a field keeps its field.
 *
 * Every sheet says what it is (window-parts.js sheetFrame: a modal dialog
 * named by its title), so a screen reader reads the sheet, not the board.
 */

const TABBABLE = 'button:not([disabled]), [href], input:not([disabled]):not([type=hidden]), select:not([disabled]), '
  + 'textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';
/** A layer that is not the one in front: parked, covered, under, leaving. */
const NOT_TOP = '.is-parked, .is-covered, .is-under, .is-closing, .is-leaving, .is-off, [inert]';
/** A field somebody types into: the card never takes the focus from it. */
const FIELD = 'input:not([type=button], [type=checkbox], [type=radio], [type=range], [type=submit], [type=reset]), textarea, [contenteditable=""], [contenteditable="true"]';
/** Frames a layer has to come into reach (a parked page lifts `inert` a frame after its rise starts). */
const REACH_FRAMES = 30;

/** Drawn: not `display: none` or `visibility: hidden` anywhere up (an engine without checkVisibility: yes). */
const drawn = (node) => (typeof node.checkVisibility === 'function' ? node.checkVisibility({ visibilityProperty: true }) : true);

/** What Tab can land on inside `root`, in order: shown, not hidden, not out of reach. */
export function tabbablesIn(root) {
  return [...root.querySelectorAll(TABBABLE)].filter((node) =>
    !node.closest('[hidden], [inert], [aria-hidden="true"]') && drawn(node));
}

/** The layer in front in the window's root: the last sheet, page or card on the glass and in reach. */
export function topLayerOf(root) {
  const layers = [...root.querySelectorAll('.hd-win__overlay')].filter((o) => o.isConnected && !o.matches(NOT_TOP));
  return layers.at(-1) ?? null;
}

const reachable = (node) => Boolean(node?.isConnected) && !node.closest('[inert]') && drawn(node);

/** Where a layer's focus goes when it comes to the front: where it was left, else Back, else Close. */
function landingOf(layer) {
  const left = layer._hfFocus;
  if (reachable(left) && layer.contains(left)) return left;
  const nodes = tabbablesIn(layer);
  return nodes.find((n) => n.matches('.hd-win__back')) ?? nodes.find((n) => n.matches('.hd-win__close'))
    ?? nodes.find((n) => !/^(INPUT|TEXTAREA|SELECT)$/.test(n.tagName)) ?? null;
}

export function installFocus(w) {
  const root = w.root;
  const doc = root?.ownerDocument;
  if (!doc?.addEventListener) return;
  /* Whether the last thing a person did was a key: a finger's tap keeps its
   * focus where the browser put it, as it always did. */
  let keys = false;
  let opener = null;
  let wanted = null;
  // Every listener here is on the document: let go with the face (window.js destroy).
  const gone = new AbortController();
  const { signal } = gone;
  w.releaseFocus = () => gone.abort();
  doc.addEventListener('pointerdown', () => { keys = false; }, { capture: true, passive: true, signal });
  doc.addEventListener('keydown', (event) => {
    keys = true;
    if (event.key !== 'Tab' || event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
    // The detail screen holds its own focus (detail/screen.js trapTab).
    if (doc.querySelector('.hd-detail:not(.is-closing)')) return;
    const active = doc.activeElement;
    // The on-screen keys belong to the field they type into.
    if (active?.closest?.('.hd-kbd')) return;
    // A dialog of its own over the window (the PIN confirm, core/actions.js;
    // a calendar event) holds its own focus.
    if (active && !root.contains(active) && active.closest('[aria-modal="true"], [role="dialog"], [role="alertdialog"], .hd-overlay')) return;
    const top = topLayerOf(root);
    if (!top) return;
    const nodes = tabbablesIn(top);
    if (!nodes.length) {
      event.preventDefault();
      return;
    }
    const first = nodes[0];
    const last = nodes.at(-1);
    // Outside the layer, or on the alert card's own box (it holds the focus
    // there when it shows): into it, at the end the key goes towards.
    if (!top.contains(active) || active === top || active.matches?.('[role="alertdialog"]')) {
      event.preventDefault();
      (event.shiftKey ? last : first).focus();
    } else if (event.shiftKey && active === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus();
    }
  }, { capture: true, signal });
  // Where the focus was in each layer, for when Back brings it to the front again.
  doc.addEventListener('focusin', (event) => {
    const layer = event.target?.closest?.('.hd-win__overlay');
    if (layer) layer._hfFocus = event.target;
  }, { capture: true, signal });

  /** Into the layer once it is in reach (a frame or a few: its rise lifts `inert`). */
  function land(layer, tries = REACH_FRAMES) {
    if (wanted !== layer || topLayerOf(root) !== layer) {
      if (wanted === layer && tries > 0 && layer.isConnected && !layer.matches('.is-closing, .is-leaving, .is-off')) {
        globalThis.requestAnimationFrame?.(() => land(layer, tries - 1));
      }
      return;
    }
    if (layer.contains(doc.activeElement)) return;
    const target = landingOf(layer);
    if (target && reachable(target)) target.focus();
    else if (tries > 0) globalThis.requestAnimationFrame?.(() => land(layer, tries - 1));
  }

  /* The alert card's focus: where it came from, and the card holding it. */
  let cardReturn = null;
  let cardHeld = null;

  /** The alert card `overlay` is on the glass (window-attention.js): it takes the focus, once in reach. */
  w.focusCard = (overlay) => {
    const card = overlay?.querySelector?.('[role="alertdialog"]');
    if (!card) return;
    const active = doc.activeElement;
    // Somebody typing keeps their field: on the on-screen keys (core/keyboard.js),
    // or on a phone's or tablet's own keyboard, which never sets that class.
    if (doc.documentElement?.classList.contains('hd-kbd-open') || active?.matches?.(FIELD)) return;
    // One card for another keeps where the first one came from. With nothing
    // focused (the card's arrival held the sheet under it, which lets go of its
    // focus), where that sheet's focus was.
    if (!cardHeld) cardReturn = active && active !== doc.body && !active.closest('.is-attention') ? active : heldFocus();
    cardHeld = overlay;
    const take = (tries = REACH_FRAMES) => {
      if (cardHeld !== overlay || !overlay.isConnected) return;
      if (overlay.contains(doc.activeElement)) return;
      if (topLayerOf(root) === overlay && reachable(card)) card.focus({ preventScroll: true });
      else if (tries > 0) globalThis.requestAnimationFrame?.(() => take(tries - 1));
    };
    take();
  };

  /** The alert card `overlay` is going: the focus goes back where it was, if it was in the card. */
  w.unfocusCard = (overlay) => {
    if (!overlay) return;
    if (cardHeld !== overlay) {
      // The card that took it was replaced by this one, which then went before
      // it ever showed: nothing to give back, and nothing left held.
      if (cardHeld && !cardHeld.isConnected) {
        cardHeld = null;
        cardReturn = null;
      }
      return;
    }
    cardHeld = null;
    const back = cardReturn;
    cardReturn = null;
    // The layer under it comes back over a frame or a few (its `inert` lifts): wait for it.
    const give = (tries = REACH_FRAMES) => {
      const active = doc.activeElement;
      const lost = !active || active === doc.body || !active.isConnected || overlay.contains(active);
      if (!lost || !back?.isConnected) return;
      if (reachable(back)) back.focus({ preventScroll: true });
      else if (tries > 0) globalThis.requestAnimationFrame?.(() => give(tries - 1));
    };
    give();
  };

  /** Where the focus was in the window's layers held under the card: the top one's. */
  function heldFocus() {
    const layers = [...root.querySelectorAll('.hd-win__overlay:not(.is-attention)')].filter((o) => o.isConnected && o._hfFocus?.isConnected);
    return layers.at(-1)?._hfFocus ?? null;
  }

  /** The window's navigation changed (window-open.js onChange): `top` is the new top entry, or null. */
  w.focusLayer = (top) => {
    const layer = top?.overlay ?? top?.root ?? null;
    if (layer && !opener) {
      const active = doc.activeElement;
      opener = active && active !== doc.body && !active.closest('.hd-win__overlay') ? active : null;
    }
    if (!layer) {
      const back = opener;
      opener = null;
      wanted = null;
      const active = doc.activeElement;
      const lost = !active || active === doc.body || !active.isConnected || Boolean(active.closest('.hd-win__overlay'));
      if (keys && lost && reachable(back)) back.focus();
      return;
    }
    wanted = layer;
    if (keys) land(layer);
  };
}
