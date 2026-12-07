/**
 * The panel's surfaces (runtime/index.js, `bootRuntime`): the now-playing dock
 * and what widgets may know of it, the toasts, and the renderer with the
 * context every widget gets.
 */

import { refreshGlass } from '../core/glass.js';
import { el } from '../core/dom.js';
import { scopeOf } from '../core/playing.js';
import { openMediaDetail } from '../detail/media.js';
import { openMoreInfo } from '../detail/more-info.js';
import { createNowPlaying } from './nowplaying.js';
import { musicModePress, openMusicMode } from '../pages/music-mode/index.js';
import { DashboardRenderer, isHeld } from './renderer.js';

/** Builds the dock, the toasts and the renderer onto the boot's shared `rt` (runtime/index.js). */
export function createSurface(rt) {
  const { mountPoint, connection, callService, api, pageId, confirm, allowedEmbedHosts, surface, backdrop, status, toastHost, frigate, streams } = rt;

  /* Who wants to know when the bar comes and goes. The playing chip in the
   * status strip is the dismissed bar's way back (D1), so it has to repaint
   * on that edge — and it is a widget, which means it can only learn through
   * its context. A listener set rather than `renderer.refresh()`: a full
   * repaint of every widget every time somebody pauses is a cost the Pi does
   * not need for one chip's chevron. */
  const dockListeners = new Set();
  const dockApi = {
    get collapsed() { return dock.collapsed; },
    /* Which player the bar is about. The strip's handle chip names it while
     * the bar is folded away over a player this board does not scope
     * (D2/D-b); `createNowPlaying` already exposes it and nothing new is
     * computed. */
    get player() { return dock.entityId; },
    show: () => dock.show(),
    onChange(fn) { dockListeners.add(fn); return () => dockListeners.delete(fn); },
  };

  const dock = createNowPlaying({
    root: mountPoint,
    callService,
    notify: (message, tone) => notify(message, tone),
    // Fires when the bar appears or leaves, and on a Hide.
    onDockChange: () => {
      for (const fn of dockListeners) fn();
    },
    // Per dashboard, and read live: the dock outlives a board switch, so a value
    // captured at construction would be whichever board loaded first.
    showWhilePaused: () => connection.dashboard?.dock_while_paused !== false,
    // Default on; a board opts out by saying dock_enabled: false.
    enabled: () => connection.dashboard?.dock_enabled !== false,
    // The board's own speakers, when it has named any. One field, read through
    // one function — the dock's scope and the music face's scope were never
    // two questions. Empty keeps the derivation, right for a one-zone house.
    preferredPlayers: () => scopeOf(connection.dashboard),
    // While a music mode session runs, the bar opens its screen (opt-in: a
    // tap, never a push). Not under the saver, for the reason below.
    onOpenMusicMode: () => {
      if (rt.screensaver.active) return;
      openMusicMode({ api, notify });
    },
    // The same screen, built ahead while the finger is still on the bar or its chip.
    pressMusicMode: (node, when) => musicModePress(node, () => (rt.screensaver.active || !when() ? null : [{ api, notify }, {}])),
    onOpen: (entityId) => {
      /* The saver's dock carve-out keeps the transport working over the clock
       * and photo faces — but `open` mounts the detail screen UNDER the saver
       * (1000 against its 9000) while `hd-has-detail` hides the dockwrap. From
       * the glass: the bar vanishes, nothing else visibly happens, and the
       * next wake reveals a full-screen player nobody asked for. Pause and
       * volume stay live, which is the carve-out's stated purpose; opening a
       * screen waits until the panel is awake. */
      if (rt.screensaver.active) return;
      openMediaDetail(
        entityId,
        {
          states: connection.states,
          callService,
          notify,
          // The dock builds this context by hand rather than reusing a
          // widget's, and it was missing `api` — so the media screen opened
          // from the dock offered a Search button that could not search. It
          // threw on the first keystroke and the screen simply said nothing
          // was found. Anything the detail screens can reach has to be here.
          api,
          /* A detail screen that derives its own rooms needs the board, and a
           * ctx assembled by hand that is missing what every widget ctx
           * carries (:473, :496) is how the dock's sheet came to differ from
           * the tile's. `registryInfo` is read at call time — it is assigned
           * from the hello frame, after this closure is built. */
          dashboard: connection.dashboard,
          registry: rt.registryInfo,
          openMoreInfo: (entityId, { config = null } = {}) =>
            openMoreInfo(entityId, {
              states: connection.states,
              callService,
              notify,
              api,
              dashboard: connection.dashboard,
              registry: rt.registryInfo,
              // The card's own config, so the screen wears the name the card
              // wears rather than the entity id's.
              config,
            }),
        },
      );
    },
  });
  mountPoint.replaceChildren(backdrop, surface, dock.root, status, toastHost);

  const notify = (message, tone = 'info') => {
    /* A burst collapses rather than stacks. Ten failed service calls while
     * the server is down are one fact, not ten toasts marching up the screen
     * — a repeat of the newest toast just restarts its clock, and anything
     * beyond the three most recent gives up its slot to the newcomer. */
    const newest = toastHost.lastElementChild;
    if (newest?.textContent === message) {
      clearTimeout(newest._timer);
      newest._timer = setTimeout(() => { newest.remove(); refreshGlass(); }, 4000);
      return;
    }
    if (toastHost.childElementCount >= 3) {
      while (toastHost.childElementCount >= 3) toastHost.firstElementChild.remove();
      refreshGlass();
    }
    const toast = el('div', { class: ['hd-toast', `hd-toast--${tone}`], text: message });
    toastHost.appendChild(toast);
    toast._timer = setTimeout(() => { toast.remove(); refreshGlass(); }, 4000);
  };

  const isUrlAllowed = (url) => {
    try {
      const host = new URL(url, window.location.origin).host;
      return host === window.location.host || allowedEmbedHosts.includes(host);
    } catch {
      return false;
    }
  };

  const renderer = new DashboardRenderer(surface, {
    makeContext: (instance, widget, states) => ({
      config: instance.config ?? {},
      actions: instance.actions ?? {},
      state: states?.[instance.config?.entity_id ?? instance.config?.entity] ?? null,
      states: states ?? {},
      mode: 'runtime',
      // A phone or tablet in a hand, from the same `isHeld()` predicate that
      // publishes `data-held` on the canvas. Widgets that must yield the
      // vertical axis to scroll read it — the light tile defaults drag-to-dim
      // off on held boards, where dimming lives behind hold (RUNTIME-FIX #2).
      held: isHeld(renderer?.profile),
      /* The screen this page is (a wall's or a tablet's device token), or
       * null for a person signed in on their phone: the phone-only things
       * (sending a photo to the screens) offer themselves on that. */
      panelId: rt.panelId ?? null,
      /* Is somebody using the panel (core/activity.js, boot-navigation.js):
       * the window builds its menu's pages ahead only while nobody is. Read
       * at mount, so a board mounted before the clock exists has none yet. */
      activity: rt.activity ?? null,
      /* The bar, as much of it as a widget may have: is it dismissed, bring
       * it back, and tell me when that changes. The status strip's playing
       * chip is the dismissed bar's way back (D1) and needs all three. */
      dock: dockApi,
      dashboard: connection.dashboard,
      pageId: renderer?.pageId ?? pageId,
      widget,
      callService,
      /* The generic v2 detail screen, under the name every call site already
       * uses (`ctx.openMoreInfo`, base.js's hold default, the alert fallback,
       * a group's non-light member). Same signature the retired modal had, so
       * the whole house arrived on the new surface without a widget edit —
       * and the `states` it reads are the live map on the connection, not the
       * snapshot this context closed over. */
      openMoreInfo: (entityId, { config = null } = {}) =>
        openMoreInfo(entityId, {
          states: connection.states,
          callService,
          notify,
          api,
          /* The same two the dock's hand-built ctx carries (:425), and for
           * the same reason: a detail screen that derives its own rooms
           * needs the board, and this ctx — the one behind base.js's hold
           * default, the alert fallback and a group's non-light member — is
           * built by hand beside a widget context that has both. Without
           * them the sheet you reach by holding a tile lists the board's
           * rooms in the alphabetical house order instead of the order the
           * board authored, and a registry-declared television comes back. */
          dashboard: connection.dashboard,
          registry: rt.registryInfo,
          config,
        }),
      confirm,
      navigate: (target) => rt.navigateTo(target),
      notify,
      isUrlAllowed,
      api,
      registry: rt.registryInfo,
      players: rt.players,
      templates: {
        subscribe: (widgetId, template) => connection.subscribeTemplate(widgetId, template),
        unsubscribe: (widgetId) => connection.unsubscribeTemplate(widgetId),
        onResult: (widgetId, handler) => connection.onTemplateResult(widgetId, handler),
      },
      frigate,
      streams,
      widgetId: instance.id,
      requestUpdate: () => renderer.refresh(connection.states),
    }),
  });

  Object.assign(rt, { dock, notify, renderer });
}
