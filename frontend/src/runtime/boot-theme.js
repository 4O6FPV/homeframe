/**
 * The phase and the first paint (runtime/index.js, `bootRuntime`): the theme,
 * the admin's phase pin, presence switching, the cached board painted before
 * the socket is attempted, the cold alerts, notes and messages, and the wallpaper.
 */

import { applyHousePalette } from '../core/format.js';
import { applyHouseLanguage, pinLocale } from '../core/locale.js';
import { getLocale, onWords } from '../core/i18n.js';
import { wearWorld } from '../core/world.js';
import { setAlerts } from '../core/alerts.js';
import { setMessages } from '../core/messages.js';
import { setNotes } from '../core/notes.js';
import { ThemeController } from '../core/theme.js';
import { BackgroundHost, nightDecider } from './backgrounds.js';
import { isHeld, phaseShape } from './renderer.js';
import { isDetailOpen, onDetailChange } from '../detail/screen.js';
import { OPEN_WINDOW_SHEET } from './presence.js';
import { createPresenceReroute, isViewerSession, takeArrival } from './reroute.js';
import { applyScale, applyTouchMin } from './sizing.js';
import { applyTextSize } from './text-size.js';
import { createScreenLanguage, languageOf } from './screen-language.js';
import { applyRotation } from './rotation.js';

/** Session storage, or null where the browser refuses it. */
function sessionStore() {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

/** Wires the phase, the first paint and the wallpaper onto the boot's shared `rt` (runtime/index.js). */
export function wireTheme(rt) {
  const { connection, renderer, status, pageId, panelId, dashboardId, mountGate, api, backdrop, frigate, streams, surface, notify } = rt;

  // Night is a dashboard setting, not a global one: a bedroom dims at dusk and
  // a windowless hallway is dark at noon. `auto` asks the house's own sun
  // rather than a fixed clock, which is wrong by two hours twice a year.
  //
  // Both of these are read by the cached first paint below, so they are built
  // before it rather than after. They were after, and `theme.phase` on the
  // cached path was a temporal dead zone reference — a `ReferenceError` thrown
  // out of `bootRuntime` before anything mounted, so every panel with a cache
  // came up as an empty shell. The closures capture `connection` lazily and read
  // the dashboard only when called, so nothing here needs a socket yet.
  const isNight = (now) =>
    nightDecider(
      connection.dashboard?.night_mode ?? 'auto',
      () => connection.states ?? {},
    )(now);
  // NFR-9: light/dark by time of day, with the dashboard's `theme` acting as
  // the per-room setting (a dashboard is what a room's panel displays).
  // The same decider the background uses, so the palette and the wallpaper
  // agree about what time it is.
  const theme = new ThemeController({ isNight }).start();

  /* `?phase=night` pins the phase — the admin's preview lever (#120), so the
   * 2am screen can be built and checked at 2pm. Honored ONLY on a load with no
   * `?token=`: a token means this is a panel, and a wall must not be pinnable
   * to the wrong phase by anything as accidental as a URL parameter. An
   * admin's session-cookie load has no token, and the server already refuses
   * unauthenticated loads outright. */
  const params = new URLSearchParams(window.location.search);
  // `?locale=`: the words in another language's catalog, or `en-XA`, the
  // pseudo-locale (docs/TRANSLATING.md). Before anything is drawn, and over
  // the house's own language.
  if (params.get('locale')) pinLocale(params.get('locale'));
  if (!params.get('token') && params.get('phase')) {
    theme.setPhasePin(params.get('phase'));
  }
  // A token means this document IS a wall panel, and a wall panel has no
  // cursor whatever its input hardware claims. The pointer-media query alone
  // missed the desk, whose box reports a fine pointer — and an arrow parked
  // on glass is furniture from a machine nobody is using. Session loads (the
  // admin's view-as-panel, a dev tab) have no token and keep theirs.
  if (params.get('token')) {
    document.documentElement.dataset.device = '';
  }

  /* Live presence switching (#75), the runtime half: a signed-in phone
   * follows the household. Both of its entrances — the server's
   * `presence_reroute` directive and the pocket-resume check — end at
   * `/panel`, where the server resolves again; this page never chooses a
   * board for itself. Identity is decided once, from the same two markers a
   * wall carries and a phone lacks: the injected `panel_id` and the boot
   * `?token=`. See reroute.js for every guard and why it exists. */
  const viewer = isViewerSession({ panelId, token: params.get('token') });
  const session = sessionStore();
  const reroute = createPresenceReroute({
    viewer,
    held: () => isHeld(connection.profile),
    showing: dashboardId,
    gate: mountGate,
    navigate: (url) => window.location.assign(url),
    replace: (url) => window.location.replace(url),
    // A sheet in use is never navigated away (TCH-7): the detail screens and
    // the window's own sheets both count.
    busy: () => isDetailOpen() || Boolean(document.querySelector(OPEN_WINDOW_SHEET)),
    watchBusy: (changed) => {
      // Only while a move waits: a window sheet closing is a DOM edge
      // (removed, or parked by class); a detail screen announces itself.
      const observer = new MutationObserver(changed);
      observer.observe(document.body, {
        subtree: true, childList: true, attributes: true, attributeFilter: ['class'],
      });
      const stop = onDetailChange(changed);
      return () => {
        observer.disconnect();
        stop();
      };
    },
    note: (message) => notify?.(message),
    storage: session,
  });
  // The page a reroute landed on says why, once — a status line, not a
  // dialog over the board (ERR-7).
  if (viewer) {
    const arrived = takeArrival(session);
    if (arrived) setTimeout(() => notify?.(arrived), 600);
  }

  // Offline-first: paint from cache before the socket is even attempted.
  if (connection.loadCache()) {
    // Everything the phase depends on comes from the cache too, or this paint
    // resolves no phase at all and shows the day board — briefly on a good
    // reconnect, and for as long as the outage lasts on a bad one, which is when
    // a cache is the only thing on screen.
    theme.setDashboardTheme(connection.dashboard?.theme ?? 'auto');
    theme.setNightWindow(connection.nightWindow);
    theme.setPhases(connection.dashboard?.phases);
    renderer.phase = theme.phase;
    /* The profile's scale and the household's appearance are cached with the
     * board for the same reason the night window is: they used to arrive only
     * with `hello`, so every desk cold boot (profile scale 1.4667) painted
     * its chrome and touch targets 47% small — and possibly the wrong clock
     * face — then visibly reflowed the entire board when the socket answered. */
    applyScale(connection.profile?.scale);
    applyTouchMin(connection.profile?.touch_min_px);
    applyTextSize(connection.textSize, { phone: connection.profile?.device_class === 'phone' });
    applyRotation(connection.rotation);
    if (connection.appearance) {
      // The house's language, clock and units (core/locale.js): before the
      // first paint, so a date is never drawn in the wrong order first.
      applyHouseLanguage(connection.appearance);
      theme.setAutoContrast(connection.appearance.auto_high_contrast);
      applyHousePalette(connection.appearance);
      wearWorld(connection.appearance.theme ?? null, { deviceClass: connection.profile?.device_class ?? 'wall' });
    }
    renderer.mount(connection.dashboard, connection.profile, connection.states, pageId);
    status.dataset.state = 'cached';
    status.textContent = 'Showing last known state…';
  }

  // Cold load: what is wrong right now, before the first push arrives.
  api.alerts().then(setAlerts).catch(() => {});
  api.notes().then(setNotes).catch(() => {});
  api.messages?.().then(setMessages).catch(() => {});

  // Painted into the backdrop; *marked* on the canvas, which is an ancestor
  // of the tiles and so the only place a `[data-background] .hd-tile` rule
  // can be written from.
  const backgrounds = new BackgroundHost(backdrop, {
    frigate,
    streams,
    /* One phase system for the whole board, wallpaper included.
     *
     * This used to be `isNight` — the raw sun/clock decider — which made the
     * background the last surface with a private opinion about what time it is.
     * The consequences were real and looked like bugs rather than settings: a
     * kitchen held in `day` by its own lux sensor because the lights are on
     * would still swap to its night wallpaper at sunset, so the tiles stayed
     * light and the ground behind them went dark. A phase pinned for an admin
     * preview did not reach the wallpaper at all.
     *
     * The resolved phase already folds in everything that decides this: the
     * board's `night_mode` pin (through the same `isNight` below), the panel's
     * own asleep window, the room's lux veto with its hysteresis, and the
     * board's enabled phase set. "After dark" is any phase that is not day —
     * evening and night share a palette and share a wallpaper.
     */
    isNight: () => theme.phase !== 'day',
    markerTarget: surface,
  });
  // Follow the phase the moment it moves, rather than on the next minute tick.
  theme.onChange(() => backgrounds.refresh());

  /* Re-render when the phase moves, not just when the palette does.
   *
   * The phase decides which cards exist — a board crossing into night hides all
   * but the handful marked for it — so a phase change is a *content* change, and
   * the palette swap alone would leave the previous set of cards on screen until
   * something else happened to re-mount. Evening and night share a palette, which
   * is exactly the transition that would have gone unnoticed.
   *
   * Guarded on the phase actually differing, because `onChange` also fires for
   * palette-only moves and re-mounting rebuilds every widget — which on a Pi 3
   * means restarting a camera stream for a color change. */
  theme.onChange(() => {
    if (!connection.dashboard || renderer.phase === theme.phase) return;
    // Through the gate: a phase tick landing mid-tap detaches the pressed
    // element and the tap dies. The guard re-runs inside because the deferred
    // mount reads the world at run time, and the phase may have ticked back.
    mountGate.run('phase', () => {
      if (!connection.dashboard || renderer.phase === theme.phase) return;
      const before = renderer.phase;
      renderer.phase = theme.phase;
      // Laid out the same in both phases: the palette moved (theme.js already
      // re-coloured the page), nothing to rebuild. The kept pages are keyed on
      // the phase, so re-key them in place instead of throwing them away.
      if (phaseShape(connection.dashboard, before) === phaseShape(connection.dashboard, theme.phase)) {
        renderer.rekeyHosts();
        return;
      }
      // The renderer's CURRENT page, not the boot-time closure: `pageId` here is
      // the parameter bootRuntime was called with, so a phase tick used to
      // remount the default page over whatever tab the person had navigated to.
      // Tab taps that "didn't stick" on all three panels were exactly this.
      renderer.mount(
        connection.dashboard, connection.profile, connection.states,
        renderer.pageId ?? pageId,
      );
    });
  });

  // A language other than English is fetched the first time the screen says
  // it (core/i18n.js), so the first paint can be English: redraw the page the
  // panel is on once its words arrive. Through the gate, like the phase.
  onWords((name) => {
    if (!connection.dashboard) return;
    // A catalog fetched ahead of a switch (screen-language.js) redraws
    // nothing yet: the switch redraws once, in the new language.
    if (languageOf(name) !== languageOf(getLocale())) return;
    mountGate.run('words', () => {
      if (!connection.dashboard) return;
      renderer.mount(
        connection.dashboard, connection.profile, connection.states,
        renderer.pageId ?? pageId,
      );
    });
  });

  // The screen's own language changed on its admin page (the `language`
  // directive, boot-directives.js): switched in place, then drawn again.
  const relanguage = createScreenLanguage({
    connection,
    remount: (reason) => {
      if (!connection.dashboard) return;
      mountGate.run(reason, () => {
        if (!connection.dashboard) return;
        renderer.mount(
          connection.dashboard, connection.profile, connection.states,
          renderer.pageId ?? pageId,
        );
      });
    },
  });

  Object.assign(rt, { theme, reroute, backgrounds, relanguage });
}
