/**
 * Rest and the glass (runtime/index.js, `bootRuntime`): the hardware tier, the
 * screensaver, the tablet's own senses, what the heartbeat reports the glass
 * is showing, and the on-screen keyboard.
 */

import { runAction } from '../core/actions.js';
import { bindFullyWake } from '../core/fully-wake.js';
import { attachAutoKeyboard, closeKeyboard } from '../core/keyboard.js';
import { watchGlass } from '../core/glass.js';
import { layerHealth, watchLayers } from '../core/layer.js';
import { TierController } from '../core/tier.js';
import { ScreensaverHost } from './screensaver.js';

/** Whether the person pinched the page bigger than it is (the visual viewport). */
export function isZoomed(view = globalThis.visualViewport) {
  return Boolean(view && Number(view.scale) > 1.02);
}

/** Wires the tier, the saver and the glass onto the boot's shared `rt` (runtime/index.js). */
export function wireSaver(rt) {
  const { streams, connection, api, theme, callService, confirm, notify, activity, renderer, dashboardId, mountPoint } = rt;

  // NFR-1: how much visual richness this hardware can afford. Applied from the
  // profile immediately, then verified against measured frame timing — a
  // mislabelled profile should degrade rather than stutter.
  const tier = new TierController();
  // FR-R-5: "screensaver/backlight always win" — entering dismisses whatever
  // overlay is up rather than stacking on top of a popup nobody can reach.
  const screensaver = new ScreensaverHost(mountPoint, {
    streams,
    // Ambient mode is a second dashboard, not a screensaver with extras, so it
    // needs the same live state the first one has.
    getStates: () => connection.states ?? {},
    ambientConfig: () => connection.dashboard?.ambient ?? {},
    api,
    // A night-face button is a real control. It runs through the same action
    // path as a tile, so a confirmation or a PIN still applies — a shortcut
    // here would be a way to unlock a door from a screensaver without one.
    // The board's resolved phase, so the two nights in this product are one
    // night. See `ScreensaverHost._resolveMode`. Read lazily rather than
    // captured: the theme controller outlives any number of board switches.
    phase: () => theme.phase,
    onNightAction: (button) =>
      runAction(button.action ?? { action: 'toggle' }, {
        states: connection.states,
        callService,
        confirm,
        notify,
      }, button.entity_id),
    onEnter: () => {
      rt.overlays.dismiss();
      // What a person had open and should not outlive the rest (the window's
      // pages ask for that) ends through the arbiter.
      rt.surfaces?.rest();
      // A keyboard left up behind a screensaver is a lit third of the panel
      // showing keys nobody is typing on.
      closeKeyboard();
      // Pinch zoom stays on (WCAG 1.4.4, index.html), but a wall left zoomed
      // (a palm, a child) stayed zoomed until the next deploy: nothing in a
      // page can put the visual viewport back. At rest nobody is reading it,
      // so the page loads again, at its own size.
      if (isZoomed()) rt.reloader?.schedule('zoomed', { quietMs: 2_000 });
    },
    // The touch that woke it, reported at once. Without this the server hears
    // about it on the agent's next poll, up to thirty seconds later, and can
    // put the panel back to sleep in the meantime.
    onDismiss: () => connection.noteActivity(),
  });
  // A saver already up re-resolves its face when the phase moves: the
  // clock-to-night wire ran only on enter, so a panel resting at dusk kept
  // its bare clock all night. Subscribed here, after the host exists.
  theme.onChange(() => screensaver.reresolve());
  // The tablet's own senses, Fully's or the Homeframe app's
  // (core/fully-wake.js): a face at the camera or the
  // tablet lifted wakes the rest at once, and keeps it awake while it goes on.
  // Told to the server as use, at most every few seconds: Fully can report
  // motion several times a second.
  let sensedAt = 0;
  bindFullyWake((kind) => {
    activity.touch();
    if (screensaver.active) screensaver.exit({ via: kind });
    if (Date.now() - sensedAt > 5000) {
      sensedAt = Date.now();
      connection.noteActivity();
    }
  });
  /* The heartbeat's answer to "what is the glass actually showing?" — read
   * from the saver's live state at send time, never the last commanded value.
   * The desk sat on its near-black night face for a whole day while every
   * transport-level signal stayed green; the server compares this echo with
   * its applied target and re-sends the directive when they disagree. `off`
   * is the awake dashboard, exactly as `rules/screen.py` reads it. */
  connection.setShownProvider(() => ({
    // The instruction it is following (what the server's target check
    // compares), and the face it chose to follow it with.
    screensaver: screensaver.active ? screensaver.askedMode : 'off',
    face: screensaver.active ? screensaver.mode : 'off',
    dashboard_id: dashboardId,
    // Whether somebody is using it (core/activity.js), and the glass's real
    // size — the server had neither; the viewport was assumed from the
    // profile, which is how the desk's probes ran at the wrong size.
    // Not while it rests: a rest means nobody is at it, whatever the last 90 s
    // held. A touch before a commanded rest kept reporting "in use" and the
    // server woke the kitchen nine seconds after Home Assistant rested it
    // (2026-10-28). A touch after the rest ends the rest first.
    active: activity.isActive() && !screensaver.active,
    idle_ms: Math.min(activity.idleMs(), 24 * 3600 * 1000),
    viewport: {
      w: window.innerWidth, h: window.innerHeight, dpr: window.devicePixelRatio || 1,
    },
    page_id: renderer.pageId ?? null,
    // Which published version is on the glass, and how many widgets have
    // thrown since boot: the server's publish watch rolls back a board that
    // makes this climb (api/dashboards.py).
    dashboard_version: connection.dashboard?.version ?? null,
    render_errors: renderer.stats.failed ?? 0,
    // What the last one was, so a rollback in the server's log says why.
    render_error: renderer.stats.lastError ?? null,
    // Layers whose DOM did not match their model at an idle check (core/layer.js):
    // a page left half on the glass, a sheet left inert. How many since boot, the last.
    layer_violations: layerHealth().violations,
    layer_violation: layerHealth().last,
  }));
  watchLayers();
  // Every change on the glass followed by the frames a Pi 5 wall needs to show it (core/glass.js).
  watchGlass(document);
  // A panel is a touchscreen with no keys. Every text field on it — a to-do
  // item, an `input_text`, the more-info sheet — was unreachable without
  // carrying a keyboard to the kitchen. Delegated and capture-phase, so it
  // covers fields created later by a widget refresh or an overlay.
  attachAutoKeyboard(document);

  Object.assign(rt, { tier, screensaver });
}
