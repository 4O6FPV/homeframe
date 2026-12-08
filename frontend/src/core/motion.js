/**
 * Motion — one place that decides how much of it this panel can afford.
 *
 * The runtime already had a curve and three durations, and thirty-five
 * `[data-tier='low']` rules turning individual transitions off one at a time.
 * That works right up until somebody adds the thirty-sixth transition and
 * forgets, and then a Pi Zero stutters in exactly one place nobody tested.
 *
 * So the ladder lives here instead, as a property of the panel rather than of
 * each rule:
 *
 *   high     — the full choreography: staggered arrivals, a detail screen that
 *              grows out of the card you touched
 *   standard — the same moves, shorter, with the stagger capped so a
 *              twenty-card board does not take two seconds to finish arriving
 *   low      — opacity only, no transforms, no stagger. A Pi Zero compositing
 *              twenty simultaneous transforms drops frames, and a dropped
 *              frame on a wall panel reads as a broken screen rather than as
 *              a cheap one.
 *
 * **Only transform and opacity.** Everything here animates one of the two
 * properties a compositor can handle without laying out or painting again.
 * Animating `height` or `width` on a Pi is how you get a board that hitches
 * every time a light turns on.
 *
 * **Reduced motion wins over the tier.** A person who has asked for less
 * motion has asked for it on the good hardware too, and the stylesheet's
 * blanket `prefers-reduced-motion` rule already collapses every duration —
 * this module additionally skips the *work*, so nothing is computed for an
 * animation that will not play.
 */

/** How much motion each tier gets. Durations are multipliers on the tokens. */
const LADDER = {
  high: { stagger: 26, maxStagger: 14, transforms: true },
  standard: { stagger: 18, maxStagger: 8, transforms: true },
  // No transforms at all: opacity is the one property that is free everywhere.
  low: { stagger: 0, maxStagger: 0, transforms: false },
};

export function prefersReducedMotion(view = globalThis) {
  return view?.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches === true;
}

/** How a programmatic scroll moves: instantly for a person who asked for less motion. */
export function scrollBehavior(view = globalThis) {
  return prefersReducedMotion(view) ? 'auto' : 'smooth';
}

/** The tier the document is currently painting at. */
export function currentTier(doc = globalThis.document) {
  const tier = doc?.documentElement?.dataset?.tier;
  return tier in LADDER ? tier : 'standard';
}

export function motionProfile(doc = globalThis.document, view = globalThis) {
  if (prefersReducedMotion(view)) return { ...LADDER.low, stagger: 0, maxStagger: 0 };
  return LADDER[currentTier(doc)];
}

/**
 * Stagger a set of cards so a board assembles rather than blinking into place.
 *
 * The delay is capped, not per-index: on a twenty-card board a flat 26ms each
 * means the last card lands half a second after the first, which stops reading
 * as choreography and starts reading as slow. Past the cap everything shares
 * the final delay and arrives together, which is what the eye expects anyway —
 * it has stopped tracking individual cards by then.
 */
export function stagger(elements, { doc, view } = {}) {
  const profile = motionProfile(doc ?? globalThis.document, view ?? globalThis);
  const list = [...elements];
  if (!profile.stagger) {
    // Explicitly cleared rather than left unset: a card re-used from a previous
    // render would otherwise keep the delay it was given last time.
    for (const element of list) element.style.removeProperty('--hd-enter-delay');
    return;
  }
  list.forEach((element, index) => {
    const step = Math.min(index, profile.maxStagger);
    element.style.setProperty('--hd-enter-delay', `${step * profile.stagger}ms`);
  });
}

/**
 * Where a screen should appear to grow from.
 *
 * A detail screen that fades up from the middle is a screen that arrived; one
 * that expands from the card you just touched is the *same object*, larger.
 * The second tells you where the back button will put you, which is the whole
 * job of the transition.
 *
 * This is a cheap approximation of a shared-element transition rather than a
 * real one: it moves and scales the whole screen from the card's box instead of
 * matching each element inside it. A true FLIP would have to measure both
 * layouts and interpolate every child, which on a Pi costs more than the effect
 * is worth — and at 220ms nobody can tell the difference between the two.
 *
 * Returns null when there is nothing to grow from, or when this panel has no
 * transforms to spend. The caller falls back to the plain fade, which is what
 * the screen did before.
 */
export function originFrom(element, { doc, view } = {}) {
  const document_ = doc ?? globalThis.document;
  const window_ = view ?? globalThis;
  if (!element?.getBoundingClientRect) return null;
  if (!motionProfile(document_, window_).transforms) return null;

  const rect = element.getBoundingClientRect();
  // A detached or zero-sized element gives a degenerate scale, and scaling a
  // screen from zero is a flash rather than a transition.
  if (!(rect.width > 0) || !(rect.height > 0)) return null;

  const width = window_.innerWidth || document_.documentElement?.clientWidth || 0;
  const height = window_.innerHeight || document_.documentElement?.clientHeight || 0;
  if (!width || !height) return null;

  return {
    // The card's center relative to the screen's, which is the viewport's.
    x: Math.round(rect.left + rect.width / 2 - width / 2),
    y: Math.round(rect.top + rect.height / 2 - height / 2),
    // One scale from the larger ratio, not two. Scaling x and y independently
    // stretches the type inside during the transition, which is far more
    // noticeable than the screen being slightly the wrong shape for 200ms.
    scale: Math.max(rect.width / width, rect.height / height),
  };
}

/** Write an origin onto an element as the custom properties the CSS reads. */
export function applyOrigin(element, origin) {
  if (!element || !origin) return false;
  element.style.setProperty('--hd-from-x', `${origin.x}px`);
  element.style.setProperty('--hd-from-y', `${origin.y}px`);
  element.style.setProperty('--hd-from-scale', String(Number(origin.scale.toFixed(4))));
  element.dataset.grown = 'true';
  return true;
}

/**
 * Present a few extra frames after a repaint, so a stale swapchain converges.
 *
 * (2026-11-29: what it cures is frames reaching the glass only once two more
 * follow; core/glass.js watchGlass now tails every change, this included.)
 *
 * ANGLE's GLES backend on the Pi's V3D driver keeps presenting buffers that
 * still hold the previous paint of a partially-damaged region (c3a2339
 * measured it; the Vulkan cure wedged the GPU harder — see tiers.py — so the
 * class is lived with at the source instead). A once-a-minute clock digit is
 * its worst victim: the repaint lands in one buffer, ambient motion keeps the
 * swapchain rotating, and the digit alternates old/new until the next minute.
 * Nudging a paint-only property for consecutive frames damages the node's
 * region into every buffer in the chain: `frames` damaged frames, then one
 * clean one. Five frames a minute costs nothing a wall can feel.
 *
 * Every damaged frame has to actually differ from the one before it. The
 * first version of this alternated `0.995` with the empty value counting down
 * from four, so two of its four frames wrote what was already there — one
 * buffer short of the chain, and the kitchen's old minute came back after
 * 0.4s (MEASURED 2026-09-15). Each nudge is a real ±1-2/255 raster step, none
 * of them visible, and the counter that picks them persists across chains so
 * two settles overlapping on one node (the minute's, then an alert's) still
 * never write the same value twice running.
 *
 * One chain per node: a settle that starts while another is in flight takes
 * over rather than interleaving, so the region is damaged for exactly
 * `frames` more frames and then left clean. Nothing is spent on the low tier:
 * software compositing has no swapchain to converge.
 */
const chains = new WeakMap();
const NUDGES = ['0.995', '0.99', '0.985'];

export function settleRepaint(node, frames = 4) {
  if (!node || typeof requestAnimationFrame !== 'function') return;
  if (currentTier(node.ownerDocument) === 'low') return;
  const state = chains.get(node) ?? { token: 0, n: 0 };
  state.token += 1;
  chains.set(node, state);
  const token = state.token;
  let left = Math.max(1, frames);
  const step = () => {
    if (state.token !== token) return; // superseded by a newer chain
    if (!node.isConnected) {
      node.style.opacity = '';
      chains.delete(node);
      return;
    }
    if (left > 0) {
      state.n = (state.n + 1) % NUDGES.length;
      node.style.opacity = NUDGES[state.n];
      left -= 1;
      requestAnimationFrame(step);
      return;
    }
    node.style.opacity = '';
    chains.delete(node);
  };
  requestAnimationFrame(step);
}

