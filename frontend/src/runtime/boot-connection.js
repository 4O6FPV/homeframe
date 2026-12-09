/**
 * What the server says (runtime/index.js, `bootRuntime`): `hello` (the build,
 * the registry, the theme, the clock, the scale, the remount) and every state
 * batch, with the room's own light fed to the phase.
 */

import { setCapabilities } from '../core/capabilities.js';
import { setAlertScope, setSelfRoom } from '../core/alerts.js';
import { applyHousePalette } from '../core/format.js';
import { applyHouseLanguage } from '../core/locale.js';
import { wearWorld } from '../core/world.js';
import { updateOpenDetails } from '../detail/screen.js';
import { applyScale, applyTouchMin } from './sizing.js';
import { applyTextSize } from './text-size.js';
import { applyRotation } from './rotation.js';

/** Subscribes to `hello` and state batches, from the boot's shared `rt` (runtime/index.js). */
export function wireServer(rt) {
  const { connection, reloader, theme, tier, streams, mountGate, renderer, backgrounds, pageId, dock } = rt;

  /**
   * The bundle this page booted with.
   *
   * A deploy replaces the bundle on the server and leaves every panel running
   * the old one: the WebSocket reconnects, the board is current, and the *code*
   * is whatever was on disk when chromium started. A fix could be live on the
   * server and absent from the wall for hours — reported as "make sure when we
   * make changes in the backend they apply to the front end".
   *
   * `hello` arrives on every reconnect, so comparing the build across them is
   * the natural place to notice. Held in a closure rather than storage: a fresh
   * page has, by definition, just loaded whatever is current.
   */
  // The shell's own build when it said one (a shell the service worker kept
  // after a deploy is older than the server: its first hello reloads it), else
  // the first hello's.
  let bootBuild = rt.build ?? null;

  /* The sign-in lapsed under a page that is still up (core/connection.js
   * `auth`): a phone behind a sign-in proxy, or a session ended elsewhere.
   * Loaded again, the browser goes through the sign-in (the proxy's page, or
   * /login and back) instead of an "Offline" that never ends. A screen with a
   * device token cannot sign itself in, and loading again would only show the
   * refusal: it keeps its last board and says it is not connected. Through the
   * reloader, so it waits for a quiet moment and the storm guard holds. */
  connection.on('auth', () => {
    if (rt.panelId) {
      console.warn('homeframe: this screen\'s sign-in was refused; it keeps its last board');
      return;
    }
    console.warn('homeframe: signed out, loading the page again to sign in');
    reloader.schedule('signed-out', { quietMs: 2_000, maxWaitMs: 60_000 });
  });

  connection.on('hello', (message) => {
    // Which room this panel is in, for room-targeted house alerts.
    setSelfRoom(message?.room_id ?? null);
    // The server knows which side of the glass this is: an admin's preview
    // socket says so, a real panel's does not. A device load hides the cursor
    // — the URL-token check alone missed panels whose token travels as a
    // cookie, which is every provisioned kiosk.
    if (!message?.preview) {
      document.documentElement.dataset.device = '';
    }
    const build = message?.build;
    if (build) {
      if (bootBuild === null) {
        bootBuild = build;
      } else if (build !== bootBuild) {
        // Reload rather than re-mount: the change is in the code, and
        // re-mounting would faithfully re-run the old code. Nothing after this
        // matters, so return before touching the renderer.
        // `warn` because this is the one console level the panel keeps, and a
        // self-inflicted reload is worth being able to find in a log.
        // Not instant any more: a deploy reached every panel in the same
        // second, under whoever was using one. Idle-gated and spread over 20 s;
        // until then the panel keeps running the code it booted with, which
        // understands this server as well as it did a minute ago.
        console.warn('homeframe: bundle changed, reload scheduled', bootBuild, '->', build);
        reloader.schedule('bundle', { jitterMs: 20_000 });
      }
    }

    // Which room each entity is in. The panel cannot work this out — an
    // entity's area is inherited from its device, and the panel only ever sees
    // state — so the server sends it, scoped to this panel's own entities.
    rt.registryInfo = message?.areas ?? {};
    // The tablet's own player and its room's speakers, for Now Playing (#128).
    rt.players = message?.players;
    theme.setDashboardTheme(connection.dashboard?.theme ?? 'auto');
    // Which phases this board uses — one means pinned, several and the schedule
    // picks among those and never a phase the room has turned off.
    // The panel's own asleep hours decide deep night, so the phase resolver and
    // the agent's screen schedule cannot disagree about when 2am is.
    connection.nightWindow = message?.night_window ?? null;
    theme.setNightWindow(connection.nightWindow);
    theme.setPhases(connection.dashboard?.phases);
    // The room's own light sensor, if the board names one — its first reading
    // may already be in the hello's state set.
    feedAmbientLux();
    tier.apply(connection.profile?.resolved_tier ?? 'standard');
    // Before anything paints: a panel that draws a clock and then learns the
    // format shows the wrong one first, which on a wall is what people notice.
    // The language (spelling, the date's order), the clock and the units:
    // the house's, or the signed-in person's own (core/locale.js).
    applyHouseLanguage(message?.appearance);
    theme.setAutoContrast(message?.appearance?.auto_high_contrast);
    // The household's own accent and night ink, above `:root` so both theme
    // declarations are overridden and the derived mixes recompute.
    applyHousePalette(message?.appearance);
    // The theme the server resolved for this screen (house, room or screen).
    wearWorld(message?.appearance?.theme ?? null, { deviceClass: connection.profile?.device_class ?? 'wall' });
    applyScale(connection.profile?.scale);
    applyTouchMin(connection.profile?.touch_min_px);
    // Larger text, before the mount below fits every card at it.
    applyTextSize(connection.textSize, { phone: connection.profile?.device_class === 'phone' });
    // Turned in the browser, where nothing else can turn it (runtime/rotation.js).
    applyRotation(connection.rotation);
    // How many live streams this board may open, and whether it may at all.
    // Served rather than assumed: four is generous on a Pi 5 and more than a Pi 3
    // can decode while still answering touches.
    streams.applyCapabilities(message?.capabilities ?? {});
    // The same table by name, for what only some screens may do (core/capabilities.js).
    setCapabilities(message?.capabilities);
    // Verify once, after the first real render has settled. Measuring during
    // mount would judge the device on its worst frames.
    if (!tier._verified) {
      tier._verified = true;
      setTimeout(() => tier.verify(), 4000);
    }
    // Same stale-closure trap as the phase handler (boot-theme.js): a served dashboard
    // update must redraw the page the panel is ON, not the page it booted to.
    //
    // The phase must be current before this mount, not after. Only the cache
    // path set it, so a cache-less boot mounted with `phase: null` — which
    // `showsInPhase` reads as "show everything", and the bedroom's night-only
    // clock rendered on top of the day board until the next phase *change*.
    // `theme.onChange` cannot repair it: it fires on transitions, and a board
    // that boots into a stable phase never gets one.
    //
    // Through the gate, like every other whole-board remount: a hello is
    // network-timed — a backend deploy, a Wi-Fi blip — and one landing
    // between pointerdown and click detaches the pressed element, so the tap
    // dies with nothing in any log. Only the remount tail is deferred; the
    // bundle-reload check and the registry/theme/clock/scale applications
    // above run immediately, because none of them detach DOM and holding the
    // reload check behind a finger would be wrong.
    mountGate.run('hello', () => {
      renderer.phase = theme.phase;
      renderer.mount(
        connection.dashboard, connection.profile, connection.states,
        renderer.pageId ?? pageId,
      );
      backgrounds.apply(connection.dashboard?.background);
      // Which alerts this room cares about — set once, so all three surfaces
      // that show them cannot disagree.
      setAlertScope(connection.dashboard?.ambient);
    });
  });

  /* The phase's second input: the room's own light (DESIGN-LANGUAGE.md — clock
   * and ambient sensor together). The sensor entity is in the board's own
   * subscription via `collect_entity_ids`, not borrowed from a widget that
   * happens to want it — the resting screen already taught that lesson. */
  function feedAmbientLux(changed = null) {
    const sensor = connection.dashboard?.ambient_light_entity;
    if (!sensor) return;
    if (changed && !(sensor in changed)) return;
    theme.setAmbientLux(connection.states?.[sensor]?.state);
  }

  connection.on('states', (changed) => {
    feedAmbientLux(changed);
    const changedIds = Object.keys(changed);
    renderer.onStatesChanged(changedIds, connection.states);
    dock.update(connection.states);
    /* Live state reaches whatever detail screen is open — the third surface,
     * which until now was a frozen snapshot: the full-page player's progress
     * stopped at the moment it opened, play/pause never flipped when somebody
     * pressed pause elsewhere, and a group's member rows went stale. Each
     * screen registered an `update(states, changed)` when it opened; a panel
     * with nothing open pays a single null check. */
    updateOpenDetails(connection.states, changedIds);
  });
}
