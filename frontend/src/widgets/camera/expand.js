/**
 * Camera — full screen: claiming the screen from the panel's chrome, expanding
 * out of the tile you touched and collapsing back, an event chip's tap, and
 * the tap and Escape that drive them. Installed onto the tile by
 * `renderCamera`.
 */

import { applyOrigin, originFrom, scrollBehavior } from '../../core/motion.js';

export function installExpand(t) {
  const {
    root, state, live, events,
    claimSlot, renderStrip, stripEnabled, startEvents, stopEvents,
  } = t;

  /**
   * Tell the panel an overlay owns the screen, or has given it back.
   *
   * A z-index cannot settle this. The expanded tile is z-index 950 and the dock
   * is 500, yet the dock painted over a fullscreen camera — because a
   * `.hd-widget` wrapper carries an inline z-index from its authored `z`, and
   * any positioned ancestor with one confines the 950 to a stacking context
   * whose own index is 0. Raising the number would not help; it is being
   * compared inside the wrong context.
   *
   * So the chrome stands down instead, which is also the honest description of
   * what should happen: enlarging a camera is a request for the whole screen.
   * A flag on the root means the screensaver and more-info can use the same
   * mechanism rather than each fighting the dock separately.
   */
  const claimScreen = (owned) => {
    const rootEl = root.closest?.('.hd-root') ?? document.querySelector('.hd-root');
    if (!rootEl) return;
    if (owned) rootEl.dataset.overlay = 'camera';
    else if (rootEl.dataset.overlay === 'camera') delete rootEl.dataset.overlay;
  };

  /** Leave full screen, from wherever the request came from. */
  const collapse = () => {
    if (!state.expanded) return;
    state.expanded = false;
    root.classList.remove('is-expanded');
    const host = root.closest('.hd-widget');
    if (host) {
      host.classList.remove('hd-widget--raised');
      host.style.zIndex = host.dataset.prevZ ?? '';
      delete host.dataset.prevZ;
    }
    // The grow origin belongs to one expansion. Left behind, the *next* tap
    // animates from wherever the tile was the last time — which after a repack
    // or a page change is somewhere it no longer is.
    root.style.removeProperty('--hd-from-x');
    root.style.removeProperty('--hd-from-y');
    root.style.removeProperty('--hd-from-scale');
    delete root.dataset.grown;
    claimScreen(false);
    // Back to whatever the tile's own size justifies — an expanded tile is
    // the one case that earns a live stream, so leaving it gives the slot up
    // rather than holding it. On a one-slot panel that is the difference
    // between the next camera going live and never being able to.
    claimSlot();
    // And back to the glance order: ranked, runs of sound folded up — unless
    // the tile has no strip at all, in which case the events belonged to the
    // expanded view and leave with it: poller stopped, strip emptied and
    // hidden. A collapsed tile with the strip off does zero event work,
    // which on the desk's Cameras tab is six pollers that no longer run.
    if (!stripEnabled()) {
      stopEvents();
      state.events = [];
      events.hidden = true;
    }
    renderStrip();
  };

  /** Enter full screen — from a picture tap or an event chip. */
  const expand = () => {
    if (state.expanded) return;
    // Measured before the class lands, while the tile is still its own size
    // in the grid: this is the box the full-screen view grows out of, and
    // afterwards it is the whole viewport and there is nothing to grow from.
    //
    // Same mechanism as the detail screen, deliberately — a camera that
    // expands out of the tile you touched is the *same camera*, larger, which
    // on a page of six is the difference between knowing which one you are
    // looking at and having to read the label. `originFrom` returns null on a
    // tier with no transforms to spend, and the CSS falls back to a plain
    // cross-fade.
    applyOrigin(root, originFrom(root));
    state.expanded = true;
    root.classList.add('is-expanded');
    // The grid wrapper lifts with the tile. The canvas carries a
    // transform, so the fixed tile stacks inside it — and there its
    // z-index lost to later in-flow siblings: five thumbnails painted
    // straight over the full-screen view. Inline, not only a class,
    // because the renderer stamps every wrapper with an inline z-index
    // that would beat any stylesheet rule; the old value is stashed and
    // restored on collapse.
    const host = root.closest('.hd-widget');
    if (host) {
      host.classList.add('hd-widget--raised');
      host.dataset.prevZ = host.style.zIndex;
      host.style.zIndex = '10';
    }
    claimScreen(true);
    // Expanding is the moment a tile earns a live stream, so this is where it
    // asks for one. The manager grants the newest request first, which is what
    // makes the tile you just touched win a contested slot.
    claimSlot();
    // Full screen is the detail view: the strip drops the ranking and the
    // folds and tells it as it happened, newest first. A tile whose strip is
    // off has no poller and nothing fetched, so expanding is where its
    // events begin — "only show that on the LARGE camera view of a single
    // camera" — and collapsing is where they end.
    if (!stripEnabled()) startEvents();
    renderStrip();
  };

  /**
   * An event chip's promised tap (v2: "every event chip meets the touch
   * floor" — a floor-height button must DO something). The chip's event
   * view is the expanded strip: raw order, as it happened. The tap expands
   * the camera and lands the eye on the same event, marked and centered.
   */
  const selectEvent = (eventRecord) => {
    if (live().config?.expand_on_tap !== false) expand();
    const id = String(eventRecord?.id ?? '');
    const escaped = typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(id) : id;
    const chip = events.querySelector(`[data-event-id="${escaped}"]`);
    if (!chip) return;
    for (const other of events.querySelectorAll('.is-current')) {
      other.classList.remove('is-current');
    }
    chip.classList.add('is-current');
    try {
      chip.scrollIntoView?.({ inline: 'center', block: 'nearest', behavior: scrollBehavior() });
    } catch {
      /* an unscrollable strip is already showing the chip */
    }
  };

  Object.assign(t, { claimScreen, collapse, expand, selectEvent });
}

/** Tap expands to full quality and back. */
export function wireTap(t) {
  const { ctx, root, state, collapse, expand } = t;
  if (ctx.config?.expand_on_tap !== false) {
    // Escape as well, for a panel with a keyboard attached — and because a
    // full-screen thing with no way back is the one state worth two exits.
    const onKey = (event) => {
      if (event.key === 'Escape' && state.expanded) collapse();
    };
    document.addEventListener('keydown', onKey);
    state.unkey = () => document.removeEventListener('keydown', onKey);

    root.addEventListener('click', (event) => {
      // Event chips carry their own tap (selectEvent); the tile must not
      // also collapse or re-expand underneath it.
      if (event.target.closest('.hd-camera__event')) return;
      if (state.expanded) collapse();
      else expand();
    });
  }
}
