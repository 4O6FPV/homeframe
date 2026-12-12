/**
 * The window — Phase 5's panel face (Direction B, approved 2026-10-28).
 *
 * A panel at rest should look like the TVs: a photograph (the board's `album`
 * background, the TVs' own albums), the time, one or two lines about the day,
 * and four or five big frosted tiles for this room. Everything else is one
 * tap away: a tile opens the detail sheet the rest of the runtime already
 * has (lights with their members and scenes, a speaker with its rooms, a
 * blind, a thermostat), or flips to another page of the board (cameras,
 * music). Amber is reserved for something that needs you.
 *
 * It is a page widget, alone on a 1x1 grid page with the board's top strip
 * off, so the renderer's page keeping, prebuilding and dock reserve all work
 * on it exactly as they do on any other board.
 *
 * Config:
 *   tiles:      [{ kind, entity | entities, label, page }] — a light or cover tile opens
 *               the room sheet (every light with its switch and level, the scenes, every
 *               blind with its position); the rest open their own detail sheet
 *   scenes:     [{ entity, label }] — the room's scenes, in the sheet
 *   speakers:   { entities } — the house's speakers, for a speaker tile's sheet
 *               (Play here, Join, the rooms as chips; window-media.js)
 *   media:      { entity, tv_room, tv_volume } — media mode: while this room's
 *               music plays or its TV is in an app, the whole face becomes now
 *               playing with the TV's remote beside it (the living-room tablet)
 *   handheld:   { entity, tiles } — off the dock (the tablet app says so, or else
 *               `entity` reads 'off'), the
 *               tablet is a house remote: these tiles instead of the room's
 *
 * What needs you (core/alerts.js, the same set the strip and the resting face
 * read) takes the lock pill's place in amber; a critical one, or a tap on the
 * pill, raises the attention card: its camera when it has one, what and since
 * when, the one obvious remedy, and Dismiss — which for Home Assistant's own
 * alerts clears them on every screen and phone.
 *               kind: light | cover | media | climate | fan | scene | camera | page | entity
 *   calendars:  calendar entities for the day's next thing (none: no events)
 *   weather:    { entity } — the weather entity (default: the board chrome's)
 *   locks:      { entities } — locks for the quiet status (default: every lock in view)
 *   people:     { entities } — people for the faces (default: every person in view)
 *   (Shaped with the standard `entity`/`entities` keys on purpose: those are the
 *   keys the server and the renderer read a board's entities from, and a panel
 *   is only sent the states its board mentions.)
 *   lines:      extra context lines: [{ entity, label }] (e.g. a leave-by sensor)
 *   morning:    { from: "05:00", until: "10:00", leave_by: { entities } } — the
 *               morning brief: while it is morning and nobody in the house is asleep,
 *               the lines become the day's weather (the rain window, high and low),
 *               today's first two events, and when people leave (`*_leave_by`).
 *               With one person here (where is everyone's room, or the face the
 *               tablet recognized) it is their brief from the server (backend
 *               brief/): "Good morning, Alex", how they slept, when to leave for
 *               their first event, their events and notes for them; a phone shows
 *               its own person's. With several here (both in bed in the bedroom)
 *               it is all of theirs: "Good morning, Alex and Sam", each one's
 *               lines named, in the lines one brief takes. Whose it is, the
 *               server decides.
 *   night:      { entity: "input_select.sleep_state", states: ["drowsy", "asleep"],
 *                 (a new board's: the house's sleep entity, Setup → Look → Night)
 *                 from: "23:00", until: "06:00" } — when the face goes warm and dim:
 *               the entity's night states, else the clock window (the same rule the
 *               screen scheduler follows for the backlight); at night the photo goes
 *               too, so the face is dark even while somebody uses it
 *   glance:     "full" — a big screen's glance: the next hours and two events, not one
 *   meals:      false | { from: "14:00", until: "21:00" } — tonight's dinner from the
 *               Mealie meal plan: a line in the morning brief and through the evening
 *   rest:       "dark" (default) | "photo" | "clock" — what the idle panel shows: this
 *               page on black (clock and lines; photo and controls faded), this page
 *               over its photo, or the saver's own faces
 *   face:       "bedside" — the bedside clock (window-bedside.js): the time very large,
 *               the next alarm on this screen under it, and the Alarms sheet; the
 *               clock goes deep red at night. Unset: the window's usual glance
 *   menu_hide:  ["recipes", "meals", "shopping", "chores", "timers", "dinner"] — entries the More menu leaves out
 *               (window-menu.js): a bedroom has no use for the kitchen's
 *
 * Every entity the face reads is named in its config (locks, people, weather):
 * a panel is only sent the states its board mentions.
 */

import { settleChanges } from '../core/settle.js';
import { rememberBootLook } from '../core/boot-look.js';
import { everyMinute } from '../core/minute.js';
import { arrangeConfig } from '../core/arrange.js';
import { withCustomTiles } from '../core/custom-tiles.js';
import { onAlerts } from '../core/alerts.js';
import { onMessages } from '../core/messages.js';
import { onNotes } from '../core/notes.js';
import { el } from '../core/dom.js';
import { friendlyName, isolate } from '../core/format.js';
import { t } from '../core/i18n.js';
import { whenLayersStill } from '../core/layer.js';
import { isResting, onWake, restFace, setRestFace } from '../core/rest.js';
import { createTile } from '../widgets/base.js';
import { loadPeople, onPeopleLoaded } from '../core/people.js';
import { pressFeedback } from './window-parts.js';
import { idsOf } from './window-common.js';
import { awayWords } from './window-away.js';
import { onHaAway } from '../core/health.js';
import { isNightFor, previewNight } from './window-day.js';
import { installAttention } from './window-attention.js';
import { installMessages } from './window-messages.js';
import { installBedside } from './window-bedside.js';
import { installGlance } from './window-glance.js';
import { clockDial } from './window-viz.js';
import { installGreet } from './window-greet.js';
import { installMeals } from './window-meals.js';
import { installMenu } from './window-menu.js';
import { installOpen } from './window-open.js';
import { installFocus } from './window-focus.js';
import { installPhone } from './window-phone.js';
import { installPocket } from './window-pocket.js';
import { installPhoto } from './window-photo-menu.js';
import { installPlaying } from './window-playing.js';
import { installRooms } from './window-rooms.js';
import { installTiles } from './window-tiles.js';
import { onCloseRequest, onOpenRequest } from '../runtime/open-request.js';
/** core/settle.js on the window board: off until it costs no frame (see below). */
const SETTLE_BOARD = false;

// The face's parts are window-*.js; what other code and the tests import from
// the window is still imported from here.
export { dayWeatherLine, hourStrip, isMorningFor, isNightFor, leaveByLine, nextEventLine, nextEventLines, splitClock, todayLines, weatherLine } from './window-day.js';
export { snapshotFor } from './window-common.js';
export { tileValue } from './window-tiles.js';

/** Windows showing night now; the document goes dark while any is. */
const nightWindows = new Set();
/** Windows mounted right now (a remount overlaps the old and the new). */
let mountedWindows = 0;

function createWindowFace(ctx) {
  /* Every press from the window reaches Home Assistant through this. A refusal
   * (the server's rate limit, a board that may not touch that entity, HA down)
   * was an unhandled rejection: a page error, and nothing on the glass
   * (uicrawl on the phone, 2026-10-29). Now it is a line that says so; the
   * caller still sees the rejection if it waits on it. */
  function guarded(callService) {
    if (typeof callService !== 'function') return callService;
    /* What the press was for, by name: "That did not go through" left the
     * kitchen guessing which of six blinds had not moved (2026-11-27, a blind
     * whose hub did not answer for 20 s). */
    const named = (options) => {
      const ids = [].concat(options?.target?.entity_id ?? []).filter(Boolean);
      if (ids.length !== 1) return '';
      return isolate(friendlyName(w.live.states?.[ids[0]], {}, ids[0]));
    };
    const said = (error, options) => {
      const code = error?.code;
      const what = named(options);
      const slow = code === 'timeout' || code === 'ha_error' || /timed out/i.test(String(error?.message ?? ''));
      // A profile's refusal is calm, not a warning: "Ask an adult" (core/access.js).
      if (code === 'not_permitted') return w.showNote(error.message, 'info');
      // Home Assistant is away: the words its grayed tiles carry (window-away.js),
      // for a control that is not a tile (a sheet's switch, a dock's button).
      if (code === 'not_connected') return w.showNote(awayWords(), 'info');
      w.showNote(code === 'rate_limited' ? t('window.note.rateLimited')
        : code === 'not_allowed' ? t('window.note.notAllowed')
          : what ? t(slow ? 'window.note.thingSlow' : 'window.note.thingFailed', { what })
            : t(slow ? 'window.note.houseSlow' : 'window.note.failed'), 'warning');
    };
    return (...args) => {
      let result;
      try {
        result = callService(...args);
      } catch (error) {
        said(error, args[2]);
        return undefined;
      }
      result?.catch?.((error) => said(error, args[2]));
      return result;
    };
  }
  // A view of the runtime's context with the guarded call, reading everything else
  // through (states the renderer updates in place stay current, spreads still copy).
  const withGuard = (c) => {
    if (!c) return c;
    const safe = guarded(c.callService);
    return new Proxy(c, { get: (target, key) => (key === 'callService' ? safe : Reflect.get(target, key)) });
  };
  // The board's own arrangement of its tiles (#121, core/arrange.js): their
  // order, pins, hidden ones, sizes and rules. No arrangement: this very config.
  // The board's custom tiles (#42, core/custom-tiles.js) join the room's, then
  // the arrangement places them like any tile.
  const config = arrangeConfig(withCustomTiles(ctx.config ?? {}, ctx.dashboard?.custom_tiles), ctx.dashboard?.arrange);
  const timeNode = el('span');
  const ampmNode = el('small');
  const dateNode = el('div', { class: 'hd-win__date' });
  const linesNode = el('div', { class: 'hd-win__lines' });
  const hoursNode = el('div', { class: 'hd-win__hours', attrs: { hidden: '' } });
  // Room for more of the day: the board says so (`glance: "full"`, the 15"
  // kitchen and bedroom). Not the browser's size: the desk's 7" draws a
  // 1280x720 page too, and the extras crowded it with small type (2026-10-28).
  const roomy = () => config.glance === 'full';
  const quietNode = el('div', { class: 'hd-win__quiet' });
  const tilesNode = el('div', { class: 'hd-win__tiles' });
  const root = el('div', {
    class: 'hd-win',
    children: [
      el('div', {
        class: 'hd-win__top',
        children: [
          el('div', {
            class: 'hd-win__glance',
            children: [clockDial(), el('div', { class: 'hd-win__time', children: [timeNode, ampmNode] }), dateNode, linesNode, hoursNode],
          }),
          quietNode,
        ],
      }),
      tilesNode,
    ],
  });
  pressFeedback(root);

  /* What each painter last drew. A state batch arrives several times a second
   * in a busy room; rebuilding the row under a finger mid-tap is what dropped
   * taps and made the kitchen jump. Each painter repaints only on change. */
  const drawn = new Map();
  const changed = (key, signature) => {
    if (drawn.get(key) === signature) return false;
    drawn.set(key, signature);
    return true;
  };
  // State the painters share, declared before anything can call a painter:
  // onAlerts and onPeopleLoaded call back at once on a running page, and a
  // painter reaching a later `const` threw "before initialization" — every
  // wall's window failed on a live publish (2026-10-28).
  // Everything the face's parts share (window-*.js): the context, the nodes, and
  // the state the painters read and write. Each part adds its functions here.
  const w = {
    live: withGuard(ctx),
    // A custom tile's call (#42): the unguarded one. The tile is told the answer;
    // the glass says nothing for code that is not the household's press.
    tileCall: (...args) => (w.live && typeof ctx.callService === 'function' ? ctx.callService(...args) : Promise.reject(Object.assign(new Error('not_connected'), { code: 'not_connected' }))),
    config,
    root,
    timeNode,
    ampmNode,
    dateNode,
    linesNode,
    hoursNode,
    quietNode,
    tilesNode,
    roomy,
    changed,
    hourly: [],
    daily: [],
    events: [],
    // The morning brief for this screen (window-glance.js refreshBrief), or null.
    brief: null,
    // The house's next trip (window-glance.js refreshTrip), or null.
    trip: null,
    // Trash day as the server says it now (window-glance.js refreshTrip), or null.
    trash: null,
    // The camera snapshot tick (snapshotFor): a new picture every fifteen seconds.
    snapTick: Math.floor(Date.now() / 15_000),
    speakers: () => idsOf(config.speakers) ?? [],
    // The top of the navigation stack (window-nav.js), or null; the attention card is `card`.
    sheet: null,
    card: null,
    alerts: [],
    snapshotTimer: null,
    popupTimer: null,
    noteTimer: null,
    // Painters run when Home Assistant goes away or comes back (window-away.js):
    // an open sheet, the house menu. With it away no state batch will run them.
    awayPainters: new Set(),
    tvTimer: null,
    trackTimer: null,
  };
  // In the order the face was always built: the tiles, then the sheets, the
  // attention card (it claims attention as it is built), the house menu, media
  // mode (its first poll runs at once), and the painters. Sending a photo (a
  // phone's) is before the menu that offers it.
  installTiles(w);
  // The keyboard's place in the sheets (before them: the sheets tell it what opened).
  installFocus(w);
  installOpen(w);
  installRooms(w);
  installGreet(w);
  installAttention(w);
  installMessages(w);
  installPhoto(w);
  installMenu(w);
  installPlaying(w);
  installMeals(w);
  installGlance(w);
  // The bedside clock's alarm line and its sheet, on a `face: "bedside"` board only.
  installBedside(w);
  // On a phone the face is a page you scroll instead (window-phone.js): it
  // takes the root's children, keeping the quiet row (status, people, ⋮).
  installPhone(w);
  // On a phone-sized glass the wall face is a page that scrolls (window-pocket.js, #89).
  installPocket(w);

  /* Day and night: the palette of the whole glass. Switched by any state
   * batch, it used to land wherever the glass was: mid-slide (the sheet and
   * its tiles changing color as they moved, their own color transitions
   * restarting under the slide) or mid-fade (crawl GLITCH THEME-MIDMOVE). It
   * waits for the layers to land (core/layer.js whenLayersStill: at most 2 s),
   * the latest wish winning, so a flip and back while something moves is no
   * switch at all, never two. The first paint is at once. */
  // A detail screen (music mode, a camera) is a layer on the body, not in the
  // window, and its entrance and exit are its own CSS animations: night came
  // under music mode's grow (kitchen soak, 1 in 300 bursts).
  const detailMoving = () => [...document.querySelectorAll('.hd-detail')].some((d) =>
    d.getAnimations?.().some((a) => a.playState === 'running'));
  // And the window's own layers as they are drawn, not only as their ops say: a
  // layer's op commits at its nominal time, and on a starved renderer the slide
  // itself started late and still ran ("night came while transform on
  // hd-win__sheet.is-entity", kitchen at load 20, issue 94). Finite slides and
  // fades of a sheet or a page only; a control's own color easing is what a
  // palette change should do.
  const MOVERS = '.hd-win__overlay, .hd-win__sheet, .hd-win__greet, .hd-win__note, .hd-win__track';
  const layersDrawnMoving = () => [...root.querySelectorAll(MOVERS)].some((e) =>
    e.getAnimations?.().some((a) => {
      if (a.playState !== 'running' || a.effect?.target !== e) return false;
      const end = Number(a.effect?.getComputedTiming?.().endTime);
      return Number.isFinite(end);
    }));
  const moving = () => detailMoving() || layersDrawnMoving();
  let nightShown = null;
  let nightWanted = null;
  let nightWait = null;
  const showNight = (night) => {
    nightShown = night;
    root.classList.toggle('is-night', night);
    // Dark all the way down at night: no photo behind a panel somebody uses in
    // a dark bedroom, only the dim warm face (runtime/css/pages/window.css).
    nightWindows[night ? 'add' : 'delete'](root);
    document.documentElement.classList.toggle('hd-win-night', nightWindows.size > 0);
  };
  const setNight = (night) => {
    nightWanted = night;
    if (night === nightShown) {
      nightWait?.();
      nightWait = null;
      return;
    }
    if (nightShown === null) {
      showNight(night);
      return;
    }
    if (nightWait) return;
    // The layers' own ops are what moves (every push, pop, fade and rise is
    // one); the arbiter's transition window is a guard on taps, not motion.
    let ran = false;
    const cancel = whenLayersStill(() => {
      ran = true;
      nightWait = null;
      showNight(nightWanted);
    }, { within: root, busy: moving });
    // Nothing moving: it ran just now.
    if (!ran) nightWait = cancel;
  };
  w.setNight = setNight;

  const update = (states) => {
    w.nav.paint(states);
    w.card?.paint(states);
    // Building the menu's pages ahead waits for the board's activity clock,
    // which a context can arrive with after the first mount (window-open.js).
    w.warmNext();
    // And the camera stills the grid opens on (window-menu.js).
    w.armStills?.();
    setNight(isNightFor(config, states));
    // So a reload at night starts black, not on the day's photo (core/boot-look.js).
    rememberBootLook({ night: nightWindows.size > 0 });
    if (w.phone) {
      // No clock, day or wall tiles on a phone; its now playing is the mini player.
      w.paintQuiet(states);
      w.paintPhone(states);
      return;
    }
    w.paintHandheld(states);
    w.paintClock();
    w.paintLines(states);
    w.paintNowPlaying(states);
    w.paintQuiet(states);
    w.paintTiles(states);
    w.paintStage(states);
  };

  update(ctx.states);
  // The admin's night preview (api/admin_test.py): night now, and the day
  // back when it ends, without waiting for a state to change.
  let previewTimer = null;
  const onPreview = (event) => {
    const d = event?.detail ?? {};
    if (d.what !== 'night') return;
    const seconds = Math.max(0, Math.min(600, Number(d.seconds) || 0));
    previewNight(seconds);
    update(w.live.states);
    clearTimeout(previewTimer);
    previewTimer = seconds ? setTimeout(() => { previewNight(0); update(w.live.states); }, seconds * 1000 + 50) : null;
  };
  globalThis.addEventListener?.('homeframe-preview', onPreview);
  // "Put the calendar on this screen", asked by voice (runtime/open-request.js).
  const stopOpenRequests = onOpenRequest((path) => w.openPath?.(path));
  // "Close that", asked by voice: the open sheet, if there is one.
  const stopCloseRequests = onCloseRequest(() => { if (w.nav?.isOpen()) w.closeSheet(); });
  loadPeople().catch(() => {});
  // Last, once everything a callback can reach exists: both answer at once on
  // a page that has been running (a live publish), not only later.
  const stopAlerts = onAlerts(w.alertList);
  // Messages for a person or a room ride the same card (window-messages.js).
  const stopMessages = onMessages(w.messageList);
  const stopNotes = onNotes(() => w.paintLines(w.live.states));
  const stopPeople = onPeopleLoaded(() => w.paintQuiet(w.live.states));
  // Home Assistant away or back: the doors' pill (it must not go on saying "All
  // secure" from before, #180) and whatever registered itself, now.
  const stopAway = onHaAway(() => {
    w.paintQuiet(w.live.states);
    for (const paint of [...w.awayPainters]) paint();
  });
  // The day's lines are a wall's: a phone has its own weather and calendar.
  if (!w.phone) {
    w.refreshForecast();
    w.refreshEvents();
    w.refreshMeals();
    w.refreshBrief();
    w.refreshTrip();
  }
  // A deep link into the face (`?nav=house/rooms`, window-menu.js openPath): once, at mount.
  let deepLink = null;
  try {
    deepLink = new URLSearchParams(globalThis.location?.search ?? '').get('nav');
  } catch {
    deepLink = null;
  }
  const deepTimer = deepLink ? setTimeout(() => w.openPath(deepLink), 0) : null;
  // What the panel rests on (core/rest.js). This page itself: the controls
  // fade, leaving the clock and the day's lines in the window's own type, and
  // a touch brings it all back in place — one screen, not two faces swapping.
  // Over black by default (the household asked for a dark idle screen that
  // matches the window, 2026-10-28), over the photos, still turning, where
  // the panel is set to rest on photos (the tablet) or `rest: "photo"`;
  // `rest: "dark"` keeps it black whatever the panel says, and `rest: "clock"`
  // leaves rest to the saver's own faces.
  const restStyle = config.rest ?? 'auto';
  const releaseRest = restStyle === 'clock' ? () => {}
    : setRestFace('window', { photo: restStyle === 'photo' || restStyle === 'dark' ? restStyle : 'auto' });
  // The speaker tile and its sheet are this board's now playing; the old
  // dock bar would sit over the tiles (runtime/nowplaying.js).
  mountedWindows += 1;
  document.documentElement.classList.add('hd-has-window');
  const clock = setInterval(() => {
    if (isResting() && w.nav.isOpen()) w.closeSheet();
    if (w.phone) return;
    if (!isResting() || restFace() === 'window') {
      // The clock is the minute tick's alone (below): one writer, on the boundary.
      w.paintAlarm();
      // The brief starts and ends by the clock; the lines' own guard keeps this free.
      w.paintLines(w.live.states);
    }
    // Camera tiles take a new snapshot each tick while somebody could see them.
    if (!isResting()) {
      w.snapTick = Math.floor(Date.now() / 15_000);
      w.paintTiles(w.live.states);
    }
  }, 15_000);
  // (Superseded: core/glass.js watchGlass, installed at boot, tails every
  // change on every board.) Whatever changes on the board reaching every buffer of a Pi 5's glass
  // (core/settle.js) is OFF: on the kitchen it cost the House open a late
  // frame (slide 27 vs 22-24 ms, 2x10 opens against a build without it,
  // 2026-11-28). The clocks settle themselves (window-glance.js, photoframe.js).
  const stopSettle = SETTLE_BOARD && !w.phone ? settleChanges(root) : () => {};
  // The clock turns on the minute boundary (core/minute.js), not on the 15 s
  // interval above, which left it up to 15 s late beside the saver's clock.
  const stopMinute = everyMinute(() => {
    if (w.phone || (isResting() && restFace() !== 'window')) return;
    w.paintClock();
    w.paintAlarm();
    // A tile shown only at some hours comes and goes on the minute (#121).
    if (w.timedTiles) w.paintTiles(w.live.states);
  });
  const forecast = w.phone ? 0 : setInterval(w.refreshForecast, 30 * 60_000);
  const calendar = w.phone ? 0 : setInterval(() => { w.refreshEvents(); w.refreshBrief(); w.refreshTrip(); }, 10 * 60_000);
  const meals = w.phone ? 0 : setInterval(w.refreshMeals, 30 * 60_000);
  // Waking also rasters ahead the parked sheets that changed at rest (window-park.js).
  const stopWake = onWake(() => {
    if (w.phone) return;
    w.paintClock(); w.refreshEvents(); w.refreshBrief(); w.refreshTrip(); w.primeLater();
  });

  return {
    root,
    update(states, nextCtx) {
      if (nextCtx) w.live = withGuard(nextCtx);
      update(states);
    },
    destroy() {
      // The keyboard's document listeners go with the face (window-focus.js).
      w.releaseFocus?.();
      for (const t of [...w.roomTiles, ...w.handTiles]) clearTimeout(t.gapTimer);
      for (const t of w.roomTiles) t.custom?.destroy();
      clearTimeout(w.trackTimer);
      w.closeCard({ instant: true });
      w.closeSheet({ instant: true });
      // The kept pages go with the board: their faces stop, their nodes are let go.
      w.releaseKept();
      stopAlerts();
      stopMessages();
      stopNotes();
      w.releaseAttention();
      w.releaseGreet();
      w.releaseBedside();
      w.releasePhone();
      w.releasePocket();
      w.releasePlaying?.();
      releaseRest();
      // Only when no other window is at night: the renderer mounts the next
      // window before it destroys this one.
      nightWait?.();
      nightWait = null;
      nightWindows.delete(root);
      document.documentElement.classList.toggle('hd-win-night', nightWindows.size > 0);
      stopPeople();
      stopAway();
      w.stopPower();
      globalThis.removeEventListener?.('homeframe-preview', onPreview);
      stopOpenRequests();
      stopCloseRequests();
      clearTimeout(previewTimer);
      // Counted, not toggled: a republish mounts the new window before the old
      // one's teardown runs, and a plain remove here brought the classic
      // now-playing bar back over every window after every publish.
      mountedWindows = Math.max(0, mountedWindows - 1);
      if (mountedWindows === 0) document.documentElement.classList.remove('hd-has-window');
      clearTimeout(w.popupTimer);
      clearTimeout(w.noteTimer);
      clearInterval(w.tvTimer);
      clearInterval(clock);
      stopMinute();
      stopSettle();
      w.releaseStills?.();
      clearInterval(forecast);
      clearInterval(calendar);
      clearInterval(meals);
      clearTimeout(deepTimer);
      stopWake();
    },
  };
}

const windowWidget = {
  type: 'window',
  displayName: 'Window',
  category: 'system',
  description: 'The panel at rest: the time, the day, and big tiles for this room over the house photos.',
  defaultSize: { w: 24, h: 14 },
  minSize: { w: 8, h: 6 },
  configSchema: [],
  // Its subjects (locks, people, weather, the tiles' entities) span the house.
  watchesEverything: true,

  render(ctx) {
    const face = createWindowFace(ctx);
    const { root } = createTile(ctx, {
      subject: 'none',
      header: false,
      extraClass: ['hd-tile--has-controls', 'hd-wincard'],
      body: face.root,
    });
    root._fitPlan = () => ({ regions: [], steps: [] });
    root._face = face;
    root._destroy = () => face.destroy();
    return root;
  },

  update(root, ctx) {
    root._face?.update(ctx.states, ctx);
  },
};

export default windowWidget;
