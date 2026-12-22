/**
 * Runtime entry point — what a panel loads at `/dashboards/<id>`.
 *
 * Boot order is deliberate and is the NFR-5 / FR-R-6 requirement in code:
 * render the cached dashboard *first*, then connect. A panel whose server is
 * rebooting shows its last known dashboard immediately rather than a white
 * screen, and reconciles when the socket comes up. §11½ lists exactly this as
 * something we do better than Lovelace, which "just white-screens".
 */

import { previewPins } from './preview-pins.js';
import { startThemePreview } from './preview-theme.js';
import { confirmDialog, withPinRetry } from '../core/actions.js';
/* The bar's height, in the one place the runtime and the builder can both
 * read it: `index.js` boots a runtime the moment it is imported, so the
 * admin canvas could never have taken the constant from here. */
import { el } from '../core/dom.js';
import { loadCoverLimits } from '../core/covers.js';
import { loadIgnored } from '../core/ignored.js';
import { startInteractionLog } from '../core/interactionlog.js';
import { registerWidget, _resetRegistry } from '../widgets/registry.js';
import fallbackWidget from '../widgets/fallback.js';
import lightWidget from '../widgets/light.js';
import cameraWidget from '../widgets/camera.js';
import calendarWidget from '../widgets/calendar.js';
import templateWidget from '../widgets/template.js';
import floorplanWidget from '../widgets/picture-elements.js';
import entityGroupWidget from '../widgets/entity-group.js';
import glanceWidget from '../widgets/glance.js';
import peopleWidget from '../widgets/people.js';
// The media center and the music page stand in for themselves until they are
// loaded (widgets/media-center-lazy.js, pages/music-lazy.js).
import mediaCenterWidget from '../widgets/media-center-lazy.js';
import musicWidget from '../pages/music-lazy.js';
import windowWidget from '../pages/window.js';
import frameWidget from '../pages/frame-widget.js';
// Recipes and Meals stand in for their pages until those are loaded (pages/kitchen.js).
import { mealsWidget, recipesWidget } from '../pages/kitchen.js';
import { tier2Widgets } from '../widgets/tier2.js';
import { tier1Widgets } from '../widgets/tier1.js';
import { systemWidgets } from '../widgets/system.js';
import { PanelConnection } from '../core/connection.js';
import { setSelfPanel } from '../core/alerts.js';
import { createApi } from './api.js';
import { createFrigateApi } from './frigate.js';
import { StreamManager } from '../core/streams.js';
import { createSurface } from './boot-surface.js';
import { wireNavigation } from './boot-navigation.js';
import { wireTheme } from './boot-theme.js';
import { wireSaver } from './boot-saver.js';
import { wireServer } from './boot-connection.js';
import { wireDirectives } from './boot-directives.js';
import { wireWallWatch } from './wall-watch.js';
import { wireStatus } from './boot-status.js';
import { createVoiceIndicator } from './voice-indicator.js';
import { wireIntercom } from './intercom-boot.js';
import { createPresence } from './presence.js';
import { setIntercomCall } from '../core/intercom.js';
import { setMusicAccess } from '../core/music-access.js';
import { setNowPlayingShown } from '../core/now-playing-pref.js';
import { setWifiCard } from '../core/wifi-card.js';

// The boot's parts are boot-*.js, sizing.js and mountgate.js; what main.js and
// the tests import from the runtime is still imported from here.
export { createMountGate } from './mountgate.js';

export function registerBuiltinWidgets() {
  // The fallback registers first and is flagged as such, so `resolve()` always
  // has something to fall back to (FR-W-3).
  registerWidget(fallbackWidget, { isFallback: true });
  registerWidget(lightWidget);
  registerWidget(cameraWidget);
  registerWidget(calendarWidget);
  registerWidget(templateWidget);
  registerWidget(floorplanWidget);
  registerWidget(entityGroupWidget);
  registerWidget(glanceWidget);
  registerWidget(peopleWidget);
  registerWidget(mediaCenterWidget);
  registerWidget(musicWidget);
  registerWidget(windowWidget);
  registerWidget(frameWidget);
  registerWidget(recipesWidget);
  registerWidget(mealsWidget);
  for (const widget of tier1Widgets) registerWidget(widget);
  for (const widget of tier2Widgets) registerWidget(widget);
  for (const widget of systemWidgets) registerWidget(widget);
}

export function bootRuntime({
  mountPoint, dashboardId, pageId = null, allowedEmbedHosts = [], panelId = null, build = null,
}) {
  const api = createApi();
  const frigate = createFrigateApi();
  // One manager per panel: the concurrent-stream cap is a panel-wide budget
  // (NFR-3), which no individual widget can enforce.
  const streams = new StreamManager();
  const { draft, as } = previewPins();
  const connection = new PanelConnection({ dashboardId, pageId, draft, as });
  // The one `callService` every surface gets — the dock, the detail screens,
  // every widget, the night face. The server derives which entities need a
  // PIN from the published board and refuses with `pin_required`; wrapping
  // here means a refusal becomes one prompt and one retry for all of them,
  // rather than each caller learning about PINs (FR-SEC-5).
  const callService = withPinRetry((domain, service, options) =>
    connection.callService(domain, service, options),
  );
  // The dialog, with its options: `{ requirePin }` is what turns it into the
  // PIN prompt, and a wrapper that dropped the second argument was why no
  // board could ever show one (security-2).
  const confirm = (message, options) => confirmDialog(message, options);

  const status = el('div', { class: 'hd-status', attrs: { role: 'status' } });
  const toastHost = el('div', { class: 'hd-toasts', attrs: { 'aria-live': 'polite' } });
  const surface = el('div', { class: 'hd-canvas' });
  // The background is painted into a layer of its own, *beside* the canvas
  // rather than inside it.
  //
  // It used to be prepended straight into `surface` — which is also the
  // renderer's container, so every `replaceChildren` on a re-mount deleted it.
  // A dashboard therefore had a background for exactly as long as it took the
  // next state batch to arrive, and what was left looked like the picture
  // failing to load: the marker attribute survived, so the cards went glass
  // and the headings went white, over nothing.
  const backdrop = el('div', { class: 'hd-backdrop' });
  // Chrome, not a widget: transport controls in a tile are somewhere you have
  // to navigate to, and the point of a dock is that it is always in the same
  // place. It shows itself when something plays and hides when nothing does.
  // Fetched once per boot. Nothing waits on them: a panel that cannot reach
  // these draws everything and moves blinds their full travel, which is the
  // behavior without either feature.
  loadIgnored();
  loadCoverLimits();
  /* Which panel this is, so no wall announces its own death (core/alerts.js).
   *
   * Here and not beside `setAlertScope`: that runs inside the connection
   * handler, which is after the cold load `api.alerts().then(setAlerts)`, and
   * the window between them is exactly long enough to paint a panel's own
   * offline alert on itself. */
  setSelfPanel(panelId);
  /* The flight recorder, off unless this panel was armed.
   *
   * It lives here rather than being injected over CDP because the injected
   * version was wiped by four deploys in a row and produced an empty report
   * about an experiment that never ran. Armed from localStorage, so a reload,
   * a kiosk restart and a deploy all leave it running.
   *
   * It says so in the console, because "is it actually recording" is the
   * question the previous version got wrong. */
  if (startInteractionLog()) {
    // `info` rather than `warn`: recording is the state that was asked for, not
    // a problem. The lint rule allows only warn/error to keep stray debugging
    // out of the panel, and this is the one line that has to be readable in a
    // console someone opened specifically to check that recording is on.
    // eslint-disable-next-line no-console
    console.info('[homeframe] interaction log is RECORDING (localStorage hd.log=1)');
  }

  const rt = {
    mountPoint, dashboardId, pageId, allowedEmbedHosts, panelId, build,
    api,
    frigate,
    // Registry metadata for widgets that filter by area (FR-W-12). Replaced
    // from every hello (boot-connection.js), so it is read as `rt.registryInfo`.
    registryInfo: {},
    streams, connection, callService, confirm,
    status, toastHost, surface, backdrop,
  };
  // The rest of the boot, by concern and in the order it always ran: the dock,
  // the toasts and the renderer; navigation and the activity clock; the phase,
  // the cached first paint and the wallpaper; the saver; what the server says
  // (hello, states, directives, the connection's own status). Each adds what
  // it builds to `rt` for the ones after it.
  createSurface(rt);
  wireNavigation(rt);
  wireTheme(rt);
  wireSaver(rt);
  // Back to the home board after a quiet spell (issue #56): the server's
  // spell kept here from hello, the clock itself loaded on demand (it is
  // nothing a first paint needs, and the start-up budget is NFR-2's). After
  // the activity clock and the saver, which it asks.
  // A screen set to take no touch (#222): its guard is loaded only where it
  // is set, or was when this screen last heard (a start with the server away).
  rt.ignoreTouch = (on) => {
    let was;
    try { was = localStorage['hf.ignoreTouch']; } catch { /* no storage */ }
    if (on || was) import('./ignore-touch.js').then((m) => m.setIgnoreTouch(on)).catch(() => {});
  };
  connection.on('hello', (message) => {
    // How much of the music this screen may use (#67): music mode and the
    // music sheet draw only what it may do.
    setMusicAccess(message?.access);
    // A Guest screen's Wi-Fi card (backend moments/guest.py).
    setWifiCard(message?.access);
    rt.homeAfterS = message?.home_after_s ?? null;
    rt.homeStayOpen = message?.home_stay_open ?? null;
    rt.ignoreTouch(Boolean(message?.ignore_touch));
    // This screen's own Now Playing switch (#202).
    setNowPlayingShown(message?.now_playing);
  });
  rt.ignoreTouch();
  if (panelId) import('./home-return.js').then(({ wireHomeReturn }) => wireHomeReturn(rt)).catch(() => {});
  wireServer(rt);
  // Watch on this screen (#234): the hello says whether it may.
  wireWallWatch(rt);
  wireDirectives(rt);
  wireStatus(rt);
  // What the house is doing (voice, intercom): the edge light and one spot in
  // the face's free space, so none of it lands on the face or on each other.
  const layer = document.querySelector('.hd-root') ?? document.body;
  rt.presence = createPresence({ host: layer });
  // A tablet's voice satellite listening and answering (the app's events).
  rt.voice = createVoiceIndicator({ host: layer, presence: rt.presence });
  // Realtime voice on a wall screen (#241): the agent says when the wake word
  // was handed over; the session's code is loaded then (realtime-voice.js).
  window.addEventListener('homeframe-realtime', (event) => {
    import('./realtime-voice.js').then((m) => m.startRealtime(event.detail)).catch(() => {});
  });
  // Talking over Home Assistant's answer on a wall (#241): the same as over
  // a realtime one. Loaded at the satellite's first answer (ha-voice-turns.js).
  let haTurns = null;
  window.addEventListener('homeframe-voice', (event) => {
    const detail = event.detail;
    if (haTurns || detail?.source !== 'wall' || detail.state !== 'replying') return;
    haTurns = import('./ha-voice-turns.js')
      .then((m) => m.createHaVoiceTurns())
      .then((turns) => { turns.heard(window.__hfVoice ?? detail); return turns; })
      .catch(() => { haTurns = null; });
  });
  // Intercom calls to and from this screen (the ring card and the call bar).
  // Their code is on demand (intercom-boot.js): mounted at this screen's first call.
  // `rt`: the doorbell's ring draws the door's camera with the board's own camera widget.
  rt.intercom = wireIntercom({ host: layer, api, notify: rt.notify, presence: rt.presence, rt });
  // The layout probe (?hd-probe in the URL) sets voice and call states by hand,
  // so every screen can be checked for overlaps without a call or a satellite.
  if (/[?&]hd-probe\b/.test(window.location.search)) {
    window.__hfProbe = { voice: (detail) => rt.voice.show(detail), call: (call) => setIntercomCall(call) };
  }

  const { renderer, notify, overlays, backgrounds, theme, screensaver, tier, reroute } = rt;
  // The admin's theme gallery and editor (never on a wall: no pin with a token).
  startThemePreview({ pins: previewPins(), theme, screensaver });
  // Arrange mode's live preview (never on a wall: a draft pin needs an admin's session).
  // Loaded on demand: only the board editor's frame runs it, and start-up has no room for it.
  if (previewPins().arrange) {
    import('./preview-arrange.js').then(({ arrangeRemount, startArrangePreview }) => {
      startArrangePreview({ pins: previewPins(), apply: arrangeRemount(rt, pageId) });
    }).catch(() => {});
  }

  connection.connect();

  return { connection, renderer, notify, streams, frigate, overlays,
           backgrounds, theme, screensaver, tier, reroute, reloader: rt.reloader };
}

export { _resetRegistry };