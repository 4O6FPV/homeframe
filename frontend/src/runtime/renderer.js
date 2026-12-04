/**
 * Dashboard renderer — FR-HA-3, FR-W-1/6, FR-B-3, §7½.
 *
 * Every screen shows a window board: each page is the window (pages/window.js)
 * alone, a face that takes the whole glass itself. So the renderer lays
 * nothing out. It mounts a page's widget, keeps it current, keeps the pages
 * you have visited alive, and sizes the canvas to the profile. The grid boards
 * before the window — pages of tiles a packer fitted to each screen — are
 * retired; a page that is not a window is said to be retired on the glass
 * rather than drawn as a heap of tiles.
 *
 * **Only affected widgets update** (FR-HA-3: "widgets for unrelated entities do
 * not re-render (instrumented)"). So the renderer keeps an entity → widget
 * index built at mount, and a state change dispatches to just those widgets.
 * Updates are also coalesced into a `requestAnimationFrame`, so a burst of
 * changes paints once — the batching the proof-of-concept already proved out
 * (§2).
 */

import { el } from '../core/dom.js';
import { stagger } from '../core/motion.js';
import { isVisible } from '../core/visibility.js';
import { brokenWidget } from '../widgets/base.js';
import { resolve } from '../widgets/registry.js';

/**
 * Whether a device is held — a phone or a tablet — rather than walked past.
 *
 * The canvas says so (`data-held`), so the stylesheet can give a held screen
 * its own insets and tighter tiles, and widgets read it to yield the vertical
 * axis to scrolling.
 */
export function isHeld(profile) {
  return ['phone', 'tablet'].includes(profile?.device_class);
}

/** The page widgets that take the whole glass: the window (pages/window.js),
 *  and a Frame's photos (pages/frame.js). */
const WHOLE_GLASS = new Set(['window', 'frame']);

/** A page a screen can show: the window, or a Frame, alone. */
export function isWindowPage(page) {
  const widgets = page?.widgets ?? [];
  return widgets.length === 1 && WHOLE_GLASS.has(widgets[0]?.type);
}

/**
 * Disown a finished entrance.
 *
 * MODULE LEVEL ON PURPOSE, and this is not a style choice. A handler written
 * inside `mount()` captures that call's whole scope for as long as the
 * surface lives, and V8 gives a function scope ONE context holding every
 * context-allocated binding in it — so this listener, which mentions nothing
 * but its own event, used to pin `const previous = this.mounted` (context-
 * allocated because `retire` closes over it). The live surface held the
 * previous page's widget map, whose wrappers held the previous surface,
 * which held its own listener, which held the map before that: a chain of
 * every board the panel had drawn since boot.
 *
 * MEASURED on the desk wall 2026-09-25: 24 page changes took
 * `jsEventListeners` 104 → 2675 and DOM nodes 443 → 13342, after a forced
 * collection, and a reload put both back. A heap snapshot put 2780 of 2780
 * detached nodes on the retaining path through this one closure. A panel is
 * reloaded only on deploy, so it accumulated for as long as the wall was up.
 */
function disownEntrance(event) {
  const surface = event.currentTarget;
  if (event.target === surface) delete surface.dataset.enter;
  else if (event.target.classList?.contains('hd-widget')) {
    event.target.classList.add('hd-widget--settled');
  }
}

/** One line the server can log: which widget, which step, the error and where.
 *  A wall that only counted its failures left a rollback with no cause to find
 *  (all three walls on 2026-10-28). */
export function describeFailure(step, type, error) {
  const where = String(error?.stack ?? '').split('\n').slice(1, 3).map((l) => l.trim()).join(' < ');
  return `${type} ${step}: ${String(error?.message ?? error).slice(0, 200)}${where ? ` @ ${where.slice(0, 300)}` : ''}`;
}

/**
 * Whether a widget appears in the phase the panel is currently in.
 *
 * A widget that has said nothing appears in every phase EXCEPT night — but see
 * `widgetsForPhase`: a page that marks nothing for night is shown whole, which
 * is every window page today (the window draws its own night face).
 */
export function showsInPhase(instance, phase) {
  if (!phase) return true;
  const declared = instance?.phases;
  if (!Array.isArray(declared) || declared.length === 0) return phase !== 'night';
  return declared.includes(phase);
}

/**
 * What a board looks like in a phase: per page, the widgets shown. Two phases
 * with the same shape mount the same widgets, so a phase change between them
 * is a color change only.
 *
 * A phase change used to remount the whole board whatever it changed. The room
 * light sensor flips day/evening when somebody switches the lights (the lux veto,
 * core/theme.js), so a tap on a light tile rebuilt the window under the finger —
 * tiles and an open sheet gone and back ("flashes when I tap the lights").
 */
export function phaseShape(dashboard, phase) {
  return JSON.stringify((dashboard?.pages ?? []).map((page) => [
    page.id,
    widgetsForPhase(page.widgets ?? [], phase).map((w) => w.id),
  ]));
}

/**
 * The phase filter as a page sees it — with the one exception that keeps it safe.
 *
 * `showsInPhase`'s default hides an unmarked widget at night. A page that has
 * marked nothing for night is not a night screen, and is shown whole: a page
 * emptied at 2am because nobody said otherwise is a blank screen at the moment
 * somebody came to it. Filtering only takes effect once somebody has said
 * which widgets belong.
 */
export function widgetsForPhase(widgets, phase) {
  const kept = widgets.filter((instance) => showsInPhase(instance, phase));
  return kept.length ? kept : widgets;
}

/** Longest a page change waits for its pictures to decode (see `_showHost`). */
const REVEAL_WAIT_MS = 150;

export class DashboardRenderer {
  /**
   * @param {HTMLElement} container
   * @param {object} options { makeContext } — builds the per-widget ctx
   */
  constructor(container, { makeContext }) {
    this.container = container;
    this.makeContext = makeContext;

    this.dashboard = null;
    this.profile = null;
    this.pageId = null;
    /**
     * Which phase the panel is in, or null before a board has said.
     *
     * Widgets are filtered by it — see `showsInPhase`.
     */
    this.phase = null;

    /** widgetId → { instance, widget, element, entityIds } */
    this.mounted = new Map();
    /** entityId → Set<widgetId> — the index that keeps updates narrow */
    this.entityIndex = new Map();
    /**
     * Widgets whose subject is *the house*, not a list of entities.
     *
     * The entity index is what makes FR-HA-3 true: one sensor ticking does one
     * widget's work rather than forty. It also silently starved the one widget
     * that has no entities to declare. The status strip derives its own
     * contents by sweeping every state — that is the whole design, "it reports
     * exceptions, not inventory" — so it indexes under nothing, so it was never
     * in a flush, so it repainted only on its own minute tick and on alerts. A
     * door opening changed the strip up to sixty seconds later.
     *
     * A strip that is a minute behind is exactly the lie the chrome doctrine
     * forbids, so a widget may say it watches everything and be flushed with
     * every batch. Kept to widgets that genuinely sweep: this is an opt-out of
     * the narrow-update guarantee, and a second one would want justifying.
     */
    this.sweepers = new Set();

    this._pendingEntities = new Set();
    this._frame = null;
    /** Instrumentation for the FR-HA-3 test. */
    this.stats = { renders: 0, updates: 0, skipped: 0 };

    /**
     * Pages already built for this board, kept alive while you move between
     * them: pageId → { surface, mounted, entityIndex, sweepers }.
     *
     * MEASURED (staging nav probe, 2026-10-27): every Cameras tap on every
     * panel painted black or half-composited camera frames — 1 to 5 flash
     * frames a panel — because a page change rebuilt that page's camera tiles
     * from nothing, and no amount of poster caching inside the tile makes a
     * fresh <video>/<img> pair paint on its first frame. A page you have
     * already seen is now hidden, not destroyed, and showing it again is a
     * visibility flip plus one in-place update pass. Hidden pages release
     * their stream slots through the stream manager's IntersectionObserver
     * like any off-screen tile.
     *
     * Valid for one `_hostsKey` — the board, profile and phase that decided
     * every page. Any of those changing rebuilds from scratch exactly as
     * before.
     */
    this._hosts = new Map();
    this._hostsKey = null;
  }

  /** Everything that decides how any page of this board is built. */
  _hostsKeyFor(dashboard, profile) {
    try {
      // The whole board, not only its revision: a board edited in place
      // (a cached copy) must still rebuild.
      return JSON.stringify([dashboard ?? null, profile ?? null, this.phase]);
    } catch {
      return null;
    }
  }

  /** The phase moved without changing the page (see `phaseShape`): the kept
   *  pages are still right, so they take the new key instead of being dropped. */
  rekeyHosts() {
    if (this._hostsKey !== null) this._hostsKey = this._hostsKeyFor(this.dashboard, this.profile);
  }

  /** Is this page of the current board already built? */
  hasPage(pageId) {
    return this._hosts.has(pageId);
  }

  /**
   * Build a page of this board without showing it, so the first visit is a
   * flip like every other. Built and flipped back inside one task — no frame
   * can paint it — and only ever called while nobody is using the panel
   * (index.js, through the activity gate): building a camera page is the
   * most expensive thing a Pi does here.
   *
   * @returns {boolean} whether a page was built
   */
  prebuild(pageId, states) {
    if (!this.dashboard || !this.surface || this._hosts.has(pageId)) return false;
    // Only into the board the kept pages were built for. If anything that
    // decides a page has moved since, the next real mount rebuilds; building
    // now would take the rebuild path and strand the page on screen.
    if (this._hostsKeyFor(this.dashboard, this.profile) !== this._hostsKey) return false;
    if (!this.dashboard.pages?.some((page) => page.id === pageId)) return false;
    const current = this.pageId;
    const host = this._hosts.get(current);
    if (!host || host.surface.parentNode !== this.container) return false;
    this._prebuilding = true;
    try {
      this.mount(this.dashboard, this.profile, states, pageId);
      this._showHost(current, host, states);
    } finally {
      this._prebuilding = false;
    }
    this.stats.prebuilt = (this.stats.prebuilt ?? 0) + 1;
    return true;
  }

  /** Destroy every kept page except the entries in `keep`. */
  _dropHosts(keep = null) {
    for (const host of this._hosts.values()) {
      if (host.mounted === keep) continue;
      for (const entry of host.mounted.values()) entry.element?._destroy?.();
    }
    this._hosts.clear();
  }

  /** Show a page that is already built: no element is created or destroyed.
   *
   * `waitForImages`: Chrome does not keep pictures decoded for content that is
   * `display: none`, and decodes them when they are first painted — so a kept
   * camera page flipped straight on painted its posters black for a frame or
   * two (measured, staging, 2026-10-27). With it, the page's images are decoded
   * first and the flip lands a frame or two later on finished pictures; the
   * page you are leaving stays up meanwhile, so nothing flashes. Capped, so a
   * picture that will not decode cannot hold the page. */
  _showHost(pageId, host, states, { waitForImages = false } = {}) {
    if (this._frame !== null) {
      cancelAnimationFrame(this._frame);
      this._frame = null;
    }
    this._pendingEntities.clear();
    this.pageId = pageId;
    this.mounted = host.mounted;
    this.entityIndex = host.entityIndex;
    this.sweepers = host.sweepers;
    this.surface = host.surface;
    // Brought up to date while still hidden, so no frame can show this page's
    // numbers from when you last left it.
    this.refresh(states);
    // Its entrance ran when it was built; showing it again is a cut.
    host.surface.classList.add('hd-surface--instant');
    this.stats.shown = (this.stats.shown ?? 0) + 1;
    if (!waitForImages) {
      this._display(host.surface);
      return;
    }
    const token = {};
    this._revealToken = token;
    const pictures = [...host.surface.getElementsByTagName('img')]
      .filter((img) => img.getAttribute('src') && img.complete && img.naturalWidth > 0);
    if (!pictures.length || typeof pictures[0].decode !== 'function') {
      this._display(host.surface);
      return;
    }
    Promise.race([
      Promise.allSettled(pictures.map((img) => img.decode())),
      new Promise((resolve) => { setTimeout(resolve, REVEAL_WAIT_MS); }),
    ]).then(() => {
      if (this._revealToken === token && this.surface === host.surface) this._display(host.surface);
    });
  }

  /**
   * Make `surface` the page on screen and hide whichever one was.
   *
   * Tracked separately from `this.surface` (the page the renderer is working
   * on), because between asking for a page and its pictures being ready the
   * two differ — and a second tap in that window must still hide the page
   * that is actually showing.
   */
  _display(surface) {
    this._revealToken = null;
    this._applyProfile();
    const showing = this._visible;
    surface.hidden = false;
    surface.inert = false;
    if (showing && showing !== surface) {
      showing.hidden = true;
      showing.inert = true;
    }
    this._visible = surface;
    // Widgets that size themselves from their box (the status strip's chip
    // fold) measure now, in the task that made them visible: a size observer
    // answers a frame late, and that frame painted the strip folded wrong
    // (layout shift on every tab tap, staging, 2026-10-27).
    for (const entry of this.mounted.values()) {
      try {
        entry.element?._onShown?.();
      } catch (error) {
        console.error(`homeframe: widget "${entry.instance?.type}" failed on show`, error);
      }
    }
  }

  // --- mounting ----------------------------------------------------------

  mount(dashboard, profile, states, pageId = null) {
    /* The directional page slide is GONE, and that is a decision rather than an
     * oversight.
     *
     * The argument for it was good: a page change that simply cuts makes the eye
     * re-find everything, and sliding from the direction of the tab you pressed
     * lets you keep your place. On glass it did not read that way. Measured on
     * the kitchen wall, every tab tap slid the whole board — chrome included —
     * 18px sideways over 230ms, which is what "it jitters… resizes or moves… not
     * smooth and normal" was describing across three separate reports.
     *
     * 18px of travel is too small to read as travel and too large to be
     * invisible, so it lands as instability. The cards' own entrance is what
     * makes an arriving board feel like an arrival, and that is still there; a
     * page change within a board is now a straight cut. */
    /* A page change reconciles; it does not demolish.
     *
     * This used to call `unmount()`, which runs `_destroy()` on every widget and
     * clears every index, and then rebuilt the board from nothing. So touching a
     * tab tore down the whole panel — including the status strip and the tabs
     * themselves, which are identical on every page of a board and had no reason
     * to be rebuilt at all. That single fact is what kept regenerating the
     * "replays on every tap" family: any animation, measured size or in-flight
     * request living on a DOM node was discarded and started again whenever
     * somebody changed page.
     *
     * The old entries are kept aside and claimed by id. Anything claimed keeps
     * its element, its listeners and its place in the entity index, and is
     * refreshed through the same `_updateWidget` path an entity change uses.
     * Anything left unclaimed at the end is destroyed exactly as before — a card
     * that is genuinely not on the new page still goes away.
     *
     * That reconciliation is now the *rebuild* path only (a republish, a
     * phase or a profile change). Moving between pages of the same board
     * keeps every page it has built — see `_hosts`. */
    // A page the board does not have (removed in a republish, or remembered
    // from before one) is the first page, never a blank board.
    const known = (dashboard?.pages ?? []).some((page) => page.id === pageId);
    const target = (known ? pageId : null) ?? dashboard?.pages?.[0]?.id ?? null;
    const hostsKey = this._hostsKeyFor(dashboard, profile);
    const sameBoard = hostsKey !== null && hostsKey === this._hostsKey;
    this._arrange = JSON.stringify(dashboard?.arrange ?? null);
    if (sameBoard) {
      const kept = this._hosts.get(target);
      if (kept && kept.surface.parentNode === this.container) {
        this.dashboard = dashboard;
        this.profile = profile;
        this._showHost(target, kept, states, { waitForImages: true });
        if (!this._prebuilding) this.afterMount?.();
        return;
      }
    }
    // Same board, page not built yet: the page on screen stays alive and is
    // only hidden once the new one is in place. Otherwise everything kept is
    // destroyed, apart from the page on screen, which is reconciled below.
    const keepAlive = sameBoard && this.surface?.parentNode === this.container;
    if (!keepAlive) this._dropHosts(this.mounted);
    this._hostsKey = hostsKey;
    const leaving = keepAlive ? this.surface : null;

    const previous = keepAlive ? new Map() : this.mounted;
    this.mounted = new Map();
    // New collections rather than clear(): a kept page holds references to the
    // ones it was built with.
    this.entityIndex = new Map();
    this.sweepers = new Set();
    this._pendingEntities.clear();
    if (this._frame !== null) {
      cancelAnimationFrame(this._frame);
      this._frame = null;
    }
    /** Destroy whatever this mount did not claim. */
    const retire = () => {
      for (const [id, entry] of previous) {
        if (this.mounted.get(id) === entry) continue;
        entry.element?._destroy?.();
      }
    };

    this.dashboard = dashboard;
    this.profile = profile;
    this.pageId = target;

    const page = this._page();
    if (!page || !isWindowPage(page)) {
      retire();
      this._dropHosts();
      this._hostsKey = null;
      this.surface = null;
      this._visible = null;
      this._applyProfile();
      /* A grid board still assigned somewhere — a phone's entry board, a
       * presence rule's target — reaches here. Grid boards are retired and
       * nothing lays one out any more, so it says so rather than drawing a
       * heap of tiles the stylesheet no longer places. */
      this.container.replaceChildren(
        page
          ? brokenWidget('This board is retired', 'Put this screen on a window board in the admin')
          : brokenWidget('Dashboard has no pages', 'Build this room\'s window in the admin'),
      );
      return;
    }

    const instances = widgetsForPhase(page.widgets ?? [], this.phase);
    this._applyProfile();

    const surface = el('div', { class: 'hd-surface' });
    for (const instance of instances) {
      const prior = previous.get(instance.id);
      const node = this._canReuse(prior, instance)
        ? this._reuseWidget(prior, instance, states)
        : this._mountWidget(instance, states);
      if (node) surface.appendChild(node);
    }
    retire();
    /* And let go of what was retired.
     *
     * Nothing reads `previous` past this line — it exists to be claimed from
     * and then swept. Leaving it populated is what gave the retained chain
     * its links: any closure created in this scope keeps the whole scope, so
     * one entry left in this Map is one whole previous board kept alive. The
     * Map itself is still captured; empty, it holds nothing.
     *
     * Belt and braces with `disownEntrance` being module level. That one
     * stops today's listener from capturing this scope; this one stops the
     * NEXT closure somebody writes in `mount()` from quietly restoring the
     * leak. Either alone is sufficient today, which is exactly why both are
     * here — the next person only has to get one of them right. */
    previous.clear();
    /* An entrance belongs to a board arriving, not to every tap on a tab.
     *
     * MEASURED with e2e/motion-trace.mjs on the kitchen: a page change put the
     * chrome through a 52px travel and a full fade to zero and back, and then
     * rose every card on the arriving page, staggered out to 817ms. Close to a
     * second of the whole board moving after every tap — "it still flashes or
     * adjusts… it like resizes or moves… it's not smooth and normal".
     *
     * The choreography was written for a panel waking up to a board, and it is
     * right for that. Replayed on each of six tabs it stops being an entrance
     * and becomes the interface refusing to hold still. So it runs once per
     * dashboard and page changes are instant.
     *
     * FOLLOW-UP, measured after the first fix shipped: "touching tabs and things
     * on kitchen still like 'jitters'". This class was being added and the page
     * slid anyway, because the class was never the thing deciding. The surface
     * also carried `data-enter`, and `.hd-surface[data-enter]` — a class plus an
     * attribute — outranks `.hd-surface--instant`, which is one class. So
     * `animation: none` lost the cascade and `hd-page-in` ran regardless: caught
     * mid-flight carrying BOTH the instant class and a live `hd-page-in` at
     * `matrix(1,0,0,1,18,0)`.
     *
     * That slide is now removed at the source rather than suppressed, so there
     * is nothing left for the cascade to disagree about. This class still earns
     * its keep for the CARD entrance and the strip's chips, which are rebuilt on
     * every page change and would otherwise replay theirs. */
    const arriving = this._enteredDashboard !== this._dashboardKey(dashboard);
    if (arriving) this._enteredDashboard = this._dashboardKey(dashboard);
    else surface.classList.add('hd-surface--instant');
    // Assembled rather than blinked into place. The delay per card comes from
    // `motion.js`, which caps it — on a twenty-card board a flat per-index
    // delay means the last card lands half a second after the first, which
    // stops reading as choreography and starts reading as slow.
    // Staggering an instant page would schedule delays for animations that are
    // not running, and hand every card a stale `--hd-enter-delay`.
    if (arriving) stagger(surface.children);
    // Entrances are DISOWNED the moment they finish. `hd-page-in` and
    // `hd-card-in` run with `fill: both`, and a finished fill-retained
    // animation keeps its element's computed transform at an identity matrix
    // forever — which makes every wrapper on the page a containing block for
    // `position: fixed` descendants. That is exactly how the expanded camera
    // (`position: fixed; inset: 0`) measured 470x458: its "viewport" was the
    // grid cell of an ancestor still holding a finished entrance. Removing
    // the attribute/adding the settled class drops the animation entirely;
    // the final keyframe is the resting state, so nothing moves on screen.
    surface.addEventListener('animationend', disownEntrance);
    this._revealToken = null;
    if (leaving) {
      this.container.appendChild(surface);
      const showing = this._visible;
      if (showing && showing !== surface) {
        showing.hidden = true;
        showing.inert = true;
      }
    } else {
      this.container.replaceChildren(surface);
    }
    this._visible = surface;
    this.surface = surface;
    this._hosts.set(page.id, {
      surface,
      mounted: this.mounted,
      entityIndex: this.entityIndex,
      sweepers: this.sweepers,
    });
    this._applyVisibility(states);
    if (!this._prebuilding) this.afterMount?.();
  }

  _page() {
    const pages = this.dashboard?.pages ?? [];
    return pages.find((page) => page.id === this.pageId) ?? pages[0] ?? null;
  }

  /**
   * Fit the canvas to the profile (FR-B-2/B-3): its scale, its gutter, its
   * insets, and what kind of screen it is.
   *
   * `scale` is applied as a CSS variable rather than a transform so text stays
   * crisp and hit targets stay real. Nothing here places a widget: the window
   * takes the whole glass itself.
   */
  _applyProfile() {
    const profile = this.profile;
    if (!profile) return;
    const grid = profile.grid ?? { gap: 8 };
    const safe = profile.safe_area ?? { top: 0, right: 0, bottom: 0, left: 0 };

    const style = this.container.style;
    style.setProperty('--hd-gap', `${grid.gap}px`);
    style.setProperty('--hd-scale', String(profile.scale ?? 1));

    /* Safe areas: a held device reports its own glass; a wall's are authored.
     *
     * The profile's numbers are one model's guess — `iphone` carries 59/34,
     * which is a portrait iPhone 14 Pro and nothing else. Served verbatim,
     * every phone paid that model's notch: a notch-less 360×800 Android wore a
     * 66px dead band it does not have, and a landscape iPhone got the portrait
     * insets on the wrong edges. The device is *present* — `env()` under
     * `viewport-fit=cover` (index.html) is the glass answering for itself —
     * so on a held profile the browser's real insets are used and the
     * authored ones stand in only where there is no browser to ask.
     *
     * A wall keeps its authored pixels, byte for byte. Kiosk Chromium resolves
     * `env()` to 0, which happens to equal what every wall profile authors —
     * but "happens to equal" is not a contract, and the wall path stays the
     * literal values it has always been. */
    const held = isHeld(profile);
    const inset = (side, authored) =>
      held ? `env(safe-area-inset-${side}, 0px)` : `${authored}px`;
    style.setProperty('--hd-safe-top', inset('top', safe.top));
    style.setProperty('--hd-safe-right', inset('right', safe.right));
    style.setProperty('--hd-safe-bottom', inset('bottom', safe.bottom));
    style.setProperty('--hd-safe-left', inset('left', safe.left));
    /* The fixed chrome — toasts, sheets — hangs off `.hd-root`, outside this
     * canvas, so the canvas's variables never reach it and it was reading the
     * `:root` zeros. On a held device it needs the same real insets or it sits
     * across the home indicator. Published on the root only when held,
     * removed otherwise, so a wall's root carries no inset of its own. */
    const root = this.container.closest?.('.hd-root');
    for (const side of ['top', 'right', 'bottom', 'left']) {
      if (held) root?.style.setProperty(`--hd-safe-${side}`, `env(safe-area-inset-${side}, 0px)`);
      else root?.style.removeProperty(`--hd-safe-${side}`);
    }
    /* The gutter reaches the root the same way, on every device: the toasts
     * float off `.hd-root` at `var(--hd-gap)`, and off the root that name
     * resolved to `:root`'s literal 10px rather than the profile's own. */
    root?.style.setProperty('--hd-gap', `${grid.gap}px`);

    /* Held is a *class of device*: a phone or tablet in a hand. The
     * stylesheet's hook for everything that is true of a screen you hold and
     * false of one you walk past — the old widgets the window hosts in its
     * sheets take the phone's tighter tiles here. Carries the device class so
     * a phone can scope narrower than a tablet. A *mounted* tablet still says
     * held: held is the device class, not where it is screwed. */
    if (held) this.container.dataset.held = profile.device_class;
    else delete this.container.dataset.held;

    this.container.dataset.orientation = profile.orientation ?? 'landscape';

    /* Tight: a panel with the same furniture and less room to put it in.
     *
     * Derived from the CSS viewport, because that is what tightness is about —
     * `width / scale`, the room there is, not the panel's pixel count and not
     * its inches. The desk is 1920 at scale 2.2 = 873 CSS px and cramped; the
     * tablet is 1920 at 1.5 = 1280 and comfortable; the walls are 1920 at 1
     * and roomy. A phone is *not* tight: it is narrower than any of these and
     * gets the held treatment instead — a different one, not a smaller one. */
    const cssWidth = (profile.width ?? 0) / (profile.scale || 1);
    const tight = cssWidth > 0 && cssWidth < 1000 && profile.device_class !== 'phone';
    if (tight) this.container.dataset.tight = 'true';
    else delete this.container.dataset.tight;

    /* The pad tier of the density algebra (contract §2): one word for how
     * much room the metrics may spend — `wall` by default, `mid` for the
     * desk's tight tokens (runtime/css/tile/tight.css), `small` for the
     * phone's held ones (tile/held.css). A mounted tablet is a wall.
     *
     * `data-pad`, NOT `data-tier`: `data-tier` is already the PERFORMANCE
     * tier on the document element (core/tier.js, high|standard|low). */
    this.container.dataset.pad = profile.device_class === 'phone' ? 'small' : tight ? 'mid' : 'wall';
  }

  /** Which board this is, so a page change is told from a board change.
   *
   * The id alone would keep an entrance suppressed across a republish, and a
   * board whose layout changed under the panel deserves to arrive again. */
  _dashboardKey(dashboard) {
    return `${dashboard?.id ?? ''}@${dashboard?.revision ?? ''}`;
  }

  _mountWidget(instance, states) {
    let widget;
    let substituted = false;
    try {
      ({ widget, substituted } = resolve(instance.type));
    } catch (error) {
      this.stats.failed = (this.stats.failed ?? 0) + 1;
      return this._placeElement(
        instance,
        brokenWidget('Unknown widget', instance.type),
      );
    }

    const entityIds = collectEntityIds(instance);
    const ctx = this.makeContext(instance, widget, states);

    let element;
    try {
      element = widget.render(ctx);
      this.stats.renders += 1;
    } catch (error) {
      // A widget that throws must not take the dashboard down with it — the
      // rest of the panel keeps working and the failure is visible and local.
      console.error(`homeframe: widget "${instance.type}" failed to render`, error);
      // Counted for the heartbeat: a publish that makes this number climb is
      // rolled back by the server (api/dashboards.py publish watch).
      this.stats.failed = (this.stats.failed ?? 0) + 1;
      this.stats.lastError = describeFailure('render', instance.type, error);
      element = brokenWidget('Widget failed to render', instance.type);
    }

    if (substituted) element.classList.add('hd-widget--substituted');
    ctx.element = element;

    const wrapper = this._placeElement(instance, element);

    /* A type that does not exist is an authoring mistake, and it has to look
     * like one.
     *
     * The fallback's job is that a niche or brand-new domain still works on day
     * one, and that a removed plugin degrades to a working tile rather than a
     * hole. A *misspelled type* is a different thing entirely: it is always a
     * mistake, and it is silently survivable, which is the worst combination.
     *
     * A desk board asked for `scene` where the widget is `scenes`. Four tiles
     * fell through to the fallback and printed the entities' raw state — which
     * for a scene is the ISO time it was last activated — so the board showed
     * "2025-11-18T23:20:44.584101+00:00" four times and read as a date
     * formatting bug. The only signal was a 1px dashed outline nobody can see
     * across a room.
     *
     * So it says the type, on the tile. The widget still renders underneath: the
     * entity stays visible and controllable, which is the promise the fallback
     * exists to keep. */
    if (substituted) {
      // The class, not :has() in the stylesheet: kiosk Chromium drops :has()
      // and the badge's absolute positioning would then resolve against the
      // transformed canvas — printed over whatever tile sits top-left.
      wrapper.classList.add('hd-widget--flagged');
      wrapper.append(
        el('span', {
          class: 'hd-widget__unknown',
          text: `unknown type “${instance.type}”`,
          attrs: { role: 'note' },
        }),
      );
    }
    this.mounted.set(instance.id, { instance, widget, element, entityIds, ctx, wrapper, arrange: this._arrange });

    for (const entityId of entityIds) {
      if (!this.entityIndex.has(entityId)) this.entityIndex.set(entityId, new Set());
      this.entityIndex.get(entityId).add(instance.id);
    }
    if (widget?.watchesEverything) this.sweepers.add(instance.id);
    return wrapper;
  }

  /**
   * Would re-rendering this instance produce the same widget?
   *
   * Only then is the old element worth keeping: the type and everything the
   * render reads from decide it, because a widget that takes its config at
   * render time would otherwise keep showing the old one. A republish that changes a card's
   * config therefore rebuilds it, which is the conservative direction.
   */
  _canReuse(prior, instance) {
    if (!prior || !prior.wrapper || !prior.element) return false;
    if (prior.instance.type !== instance.type) return false;
    // The board's arrangement of its tiles (#121, core/arrange.js) is read at
    // render time from the board, not the instance: a new one rebuilds.
    if (prior.arrange !== this._arrange) return false;
    return this._renderIdentity(prior.instance) === this._renderIdentity(instance);
  }

  _renderIdentity(instance) {
    try {
      return JSON.stringify([
        instance.type,
        instance.config ?? null,
        instance.actions ?? null,
        instance.visibility ?? null,
      ]);
    } catch {
      // A config that will not serialize (a cycle, a function) cannot be
      // compared, so it is never reused. Rebuilding is always correct.
      return null;
    }
  }

  /**
   * Claim an already-mounted widget for the new page.
   *
   * The element and its listeners survive, and the widget is refreshed through
   * the same path an entity change uses, so a widget that sat on the previous
   * page for ten minutes does not come back showing ten-minute-old numbers.
   */
  _reuseWidget(prior, instance, states) {
    prior.instance = instance;
    prior.entityIds = collectEntityIds(instance);

    this.mounted.set(instance.id, prior);
    for (const entityId of prior.entityIds) {
      if (!this.entityIndex.has(entityId)) this.entityIndex.set(entityId, new Set());
      this.entityIndex.get(entityId).add(instance.id);
    }
    if (prior.widget?.watchesEverything) this.sweepers.add(instance.id);

    this._updateWidget(prior, states);
    this.stats.reused = (this.stats.reused ?? 0) + 1;
    return prior.wrapper;
  }

  _placeElement(instance, element) {
    // No placement: the window takes the whole glass itself (window.css).
    return el('div', {
      class: 'hd-widget',
      dataset: { widgetId: instance.id, widgetType: instance.type },
      children: [element],
    });
  }

  unmount() {
    this._dropHosts(this.mounted);
    this._hostsKey = null;
    for (const entry of this.mounted.values()) {
      entry.element?._destroy?.();
    }
    this.mounted = new Map();
    this.entityIndex = new Map();
    this.sweepers = new Set();
    this._pendingEntities.clear();
    if (this._frame !== null) {
      cancelAnimationFrame(this._frame);
      this._frame = null;
    }
  }

  // --- updates -----------------------------------------------------------

  /**
   * Notify the renderer that some entities changed.
   * Coalesced into one animation frame; only indexed widgets are touched.
   */
  onStatesChanged(changedEntityIds, states) {
    let anyRelevant = false;
    for (const entityId of changedEntityIds) {
      if (this.entityIndex.has(entityId)) {
        this._pendingEntities.add(entityId);
        anyRelevant = true;
      } else {
        this.stats.skipped += 1;
      }
    }
    // A batch that touched nothing indexed still concerns anything sweeping the
    // whole house — that is what makes it a sweeper. Counted as skipped above,
    // which stays true: no *tile* did any work.
    if (this.sweepers.size && changedEntityIds.length) anyRelevant = true;
    if (!anyRelevant) return;

    this._latestStates = states;
    if (this._frame !== null) return;
    this._frame = requestAnimationFrame(() => {
      this._frame = null;
      this._flush(this._latestStates);
    });
  }

  _flush(states) {
    const widgetIds = new Set(this.sweepers);
    for (const entityId of this._pendingEntities) {
      for (const widgetId of this.entityIndex.get(entityId) ?? []) widgetIds.add(widgetId);
    }
    this._pendingEntities.clear();

    for (const widgetId of widgetIds) {
      const entry = this.mounted.get(widgetId);
      if (!entry) continue;
      this._updateWidget(entry, states);
    }
    this._applyVisibility(states);
  }

  _updateWidget(entry, states) {
    const ctx = this.makeContext(entry.instance, entry.widget, states);
    ctx.element = entry.element;
    entry.ctx = ctx;

    try {
      if (typeof entry.widget.update === 'function') {
        entry.widget.update(entry.element, ctx);
        this.stats.updates += 1;
      } else {
        // No in-place update: re-render, which is correct but discards DOM.
        const replacement = entry.widget.render(ctx);
        entry.element.replaceWith(replacement);
        entry.element = replacement;
        ctx.element = replacement;
        this.stats.renders += 1;
      }
    } catch (error) {
      console.error(`homeframe: widget "${entry.instance.type}" failed to update`, error);
      this.stats.failed = (this.stats.failed ?? 0) + 1;
      this.stats.lastError = describeFailure('update', entry.instance.type, error);
    }
  }

  /** FR-W-6: hide/show widgets by entity state. */
  _applyVisibility(states) {
    for (const entry of this.mounted.values()) {
      const visible = isVisible(entry.instance.visibility, states);
      entry.wrapper.hidden = !visible;
    }
  }

  /** Re-render everything — used on publish or a page switch. */
  refresh(states) {
    for (const entry of this.mounted.values()) this._updateWidget(entry, states);
    this._applyVisibility(states);
  }
}

/** All entities a placed widget depends on, mirroring the backend's scope. */
export function collectEntityIds(instance) {
  const ids = new Set();
  const add = (value) => {
    if (typeof value === 'string' && /^[a-z][a-z0-9_]*\.[a-z0-9_]+$/.test(value)) ids.add(value);
    else if (Array.isArray(value)) value.forEach(add);
  };

  const walk = (value, depth = 0) => {
    if (depth > 12 || !value || typeof value !== 'object') return;
    for (const [key, item] of Object.entries(value)) {
      // Mirrors the backend's _ENTITY_KEYS exactly. It had drifted: the three
      // companion keys (secondary/inside/status) were subscribed by the server
      // but never indexed here, so a widget whose *companion* changed — the
      // car's charging status flipping while its battery % held still — was
      // skipped by onStatesChanged and went stale until something else on the
      // tile moved.
      if ([
        'entity_id', 'entity', 'entities', 'entity_ids', 'camera_entity',
        'secondary_entity', 'inside_entity', 'status_entity',
        'motion_entity', 'person_entity', 'sound_entities',
        'cast_targets',
      ].includes(key)) {
        add(item);
      } else {
        walk(item, depth + 1);
      }
    }
  };

  walk(instance.config);
  for (const action of Object.values(instance.actions ?? {})) {
    if (action?.entity_id) add(action.entity_id);
    walk(action?.target ?? {});
  }
  for (const condition of instance.visibility ?? []) add(condition?.entity_id);
  return [...ids];
}
