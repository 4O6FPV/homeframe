/**
 * Reactive directives (runtime/index.js, `bootRuntime`; FR-R-1/2/5):
 * the overlay host and what the server tells the panel to do.
 */

import { onAlarms, setAlarms } from '../core/alarms.js';
import { signalUpNext } from '../core/up-next-signal.js';
import { setSleepSound } from '../core/sleep-sound.js';
import { setIntercomCall } from '../core/intercom.js';
import { createCriticalWake, onAlerts, setAlerts } from '../core/alerts.js';
import { offerAttention } from '../core/attention.js';
import { createDoorbellChime, createTimerChime } from '../core/chime.js';
import { createMessageChime } from '../core/message-chime.js';
import { setCook } from '../core/cook.js';
import { setMusicMode } from '../core/music-mode.js';
import { setNowPlayingShown } from '../core/now-playing-pref.js';
import { whenFreeToGreet, whenFreeToShow } from '../core/greet.js';
import { setHaConnected } from '../core/health.js';
import { setNotes } from '../core/notes.js';
import { createMessageWake, onMessages, setMessages } from '../core/messages.js';
import { resolve as resolveWidget } from '../widgets/registry.js';
import { createAlarmRing } from './alarm-ring.js';
import { wireAlarmSunrise } from './alarm-sunrise-boot.js';
import { wireOkWake } from './okwake-boot.js';
import { OverlayHost } from './overlays.js';
import { showIdentify } from './identify.js';
import { withBase } from '../core/base.js';
import { sendToFrame } from '../core/frame-bus.js';
import { forgetWander } from './home-wander.js';
import { applyRotation } from './rotation.js';
import { requestClose, requestOpen } from './open-request.js';
import { onWatchDirective } from './wall-watch.js';

/** Builds the overlay host and subscribes to directives, from the boot's shared `rt` (runtime/index.js). */
export function wireDirectives(rt) {
  const { mountPoint, renderer, connection, whenFree, dashboardId, navigateTo, notify, reroute, screensaver, reloader, activity, api, panelId } = rt;

  // --- reactive directives (§6½, FR-R-1/2/5) ------------------------------

  const overlays = new OverlayHost(mountPoint, {
    renderWidget: (instance, context) => {
      const { widget } = resolveWidget(instance.type ?? 'entity');
      return widget.render({
        ...context,
        config: instance.config ?? {},
        actions: instance.actions ?? {},
        widgetId: `overlay-${instance.type ?? 'widget'}`,
        state: connection.states[instance.config?.entity_id] ?? null,
        states: connection.states,
      });
    },
    context: () => renderer.makeContext
      ? renderer.makeContext({ id: 'overlay', type: 'entity', config: {} }, null, connection.states)
      : {},
  });

  // A cook timer that goes off rings on every screen that shows its alert
  // (core/chime.js); the card itself is the window's attention card.
  onAlerts(createTimerChime());
  // The doorbell (backend moments/doorbell.py) rings where its card shows.
  onAlerts(createDoorbellChime());
  // A message's chime (backend messages/chime.py): the server says when, once
  // per message and screen; a page that may not sound yet plays it on its
  // first touch (core/message-chime.js).
  const messageChime = createMessageChime();
  messageChime.unlockOnGesture();
  // A critical alert wakes a resting or night screen, as an alarm does (UC-27).
  onAlerts(createCriticalWake(() => {
    activity?.touch?.();
    if (screensaver?.active) screensaver.exit({ via: 'alert' });
    connection.noteActivity?.();
  }));

  // An alarm ringing on this panel (runtime/alarm-ring.js): over everything,
  // the saver included, and the glass woken for it — the saver off, and the
  // server told somebody is here so its idle rule does not darken it again.
  const wakeForAlarm = () => {
    activity?.touch?.();
    if (screensaver?.active) screensaver.exit({ via: 'alarm' });
    connection.noteActivity?.();
  };
  const alarmRing = createAlarmRing({ panelId, api, notify, wake: wakeForAlarm });
  onAlarms(alarmRing.update);
  // The screen's own sunrise before an alarm (#85): fetched on demand, on a
  // screen with an alarm that asks for it (runtime/alarm-sunrise-boot.js).
  wireAlarmSunrise({ panelId, wake: wakeForAlarm, busy: () => activity?.inTask?.() === true });
  // The ok-to-wake clock's picture over a rest (#136): fetched on demand, on a
  // screen the server rests on the clock (runtime/okwake-boot.js).
  const okWake = wireOkWake();
  // The cold load, as the alerts' and the notes' are: what rings before the first push.
  api?.alarmsState?.().then((body) => setAlarms(body)).catch(() => {});

  /* Music mode on (re)connect: the server sends the session only while one
   * is on, so silence after a reconnect could be a session that ended while
   * this screen was away. One read, taken as the truth. */
  connection.on('hello', () => {
    api?.musicMode?.().then((body) => setMusicMode(body, Date.now(), { fresh: true })).catch(() => {});
  });

  // A message for this room (backend messages/) wakes a resting screen, as a
  // critical alert does; one that arrived while this screen was away is read
  // again on every (re)connect, as music mode is.
  onMessages(createMessageWake(() => {
    activity?.touch?.();
    if (screensaver?.active) screensaver.exit({ via: 'message' });
    connection.noteActivity?.();
  }));
  connection.on('hello', () => {
    api?.messages?.().then(setMessages).catch(() => {});
  });

  // A rest waiting for a gesture to end; a wake before it lands cancels it.
  let cancelRest = null;
  connection.on('directive', (directive) => {
    if (directive.type === 'screensaver' && (directive.state === 'off' || directive.state === false)) {
      cancelRest?.();
      cancelRest = null;
    }
    switch (directive.type) {
      case 'switch_dashboard':
        // A context switch must be flicker-free (§6½). Same dashboard means
        // just a page change; a different one is a navigation.
        whenFree('switch', directive, () => {
          if (directive.dashboard_id && directive.dashboard_id !== dashboardId) {
            // The server chose this board: it is home now, not somewhere a
            // person wandered to (runtime/home-return.js).
            forgetWander();
            window.location.assign(withBase(
              `/dashboards/${encodeURIComponent(directive.dashboard_id)}` +
                (directive.page_id ? `?page=${encodeURIComponent(directive.page_id)}` : ''),
            ));
          } else if (directive.page_id) {
            navigateTo(directive.page_id);
          }
        });
        break;

      case 'switch_page':
        if (directive.page_id) whenFree('switch', directive, () => navigateTo(directive.page_id));
        break;

      case 'popup_widget':
        if (!offerAttention(directive)) overlays.showPopup(directive);
        break;

      case 'show_button':
        overlays.showButton(directive, (activated) =>
          overlays.showPopup({ ...activated, type: 'popup_widget' }),
        );
        break;

      case 'dismiss_overlay':
        offerAttention({ type: 'dismiss_overlay' });
        overlays.dismiss();
        break;

      case 'identify':
        // "Which screen is this?" from the admin: its name and room, full screen.
        showIdentify(directive, {
          wake: () => {
            activity?.touch?.();
            if (screensaver?.active) screensaver.exit({ via: 'identify' });
          },
        });
        break;

      case 'toast':
        // A window board shows it in its own language (pages/window.js).
        if (!offerAttention(directive)) notify(directive.message ?? '', directive.tone ?? 'info');
        break;

      case 'greet':
        // Somebody Frigate recognized at this screen (backend rules/looking.py):
        // the window's greeting card, once nobody is mid-way through a sheet.
        // Only a window face shows one; elsewhere it passes unseen.
        whenFreeToGreet(activity, directive, (greeting) => offerAttention(greeting));
        break;

      case 'photo':
        // A photo somebody sent from their phone (backend pictures/send.py):
        // the window's attention card with the picture. It waits behind an
        // open sheet or a finger on the glass, as a greeting does, and one
        // that waited out its own time is not shown late. Elsewhere, a line.
        whenFreeToShow(activity, 'photo', directive, (photo) => {
          if (!offerAttention(photo)) notify(photo.message || photo.title || 'A photo was sent to the screens', 'info');
        });
        break;

      case 'cook':
        // Steps ticked and timers started on any screen (backend cook/service.py):
        // an open recipe repaints from it (pages/cook.js).
        setCook(directive);
        break;

      case 'music_mode':
        // The house's music session changed (docs/MUSIC-MODE.md), or this is
        // the state sent on connect. State only: a panel, tablet or phone is
        // never moved into music mode by a push — it is opt-in here, and
        // only a TV is opened (by its own directive).
        // An "ended" push is taken whatever its stamp: pushes come in the
        // server's order, and a screen left showing a session that is over
        // is the one thing worse than a moment of a stale one.
        setMusicMode(directive.state, Date.now(), { fresh: directive.state?.active === false });
        break;

      case 'up_next':
        // A speaker's queue was edited without a track change (backend
        // music/upnext.py): an open Now Playing list asks again (#241).
        signalUpNext(directive.queue_id);
        break;

      case 'alarms':
        // Alarms set, changed, ringing, snoozed or dismissed on any screen
        // (backend alarms service): the bedside face, its sheet and the
        // ringing view all follow it (core/alarms.js).
        setAlarms(directive);
        break;

      case 'intercom':
        // A call to or from this screen rang, connected or ended (backend
        // intercom/calls.py): the ring card and the red bar follow it.
        // `refresh` instead of a call: this wall's Intercom switch (or the
        // microphone it needs) changed, so who it can call is asked again now
        // and the menu's entry follows in seconds (backend panels/av.py).
        if (rt.intercom?.heard) rt.intercom.heard(directive);
        else setIntercomCall(directive.call);
        break;

      case 'sleep_sound':
        // This screen's sleep sound started, stopped or ran out (backend
        // alarms/sleep_sounds.py): the bedside face's button and sheet follow it.
        setSleepSound(directive);
        break;

      case 'notes':
        // A family note added or removed (backend tv/notes.py).
        setNotes(directive.notes);
        break;

      case 'message_chime':
        // A message just arrived here (backend messages/chime.py): one soft chime.
        messageChime.play(directive);
        break;

      case 'messages':
        // A message for a person or a room shown here, seen or moved on
        // (backend messages/service.py): the whole list for this screen.
        setMessages(directive.messages);
        break;

      case 'alerts':
        // Pushed rather than polled. A poll interval is a delay between a
        // smoke alarm and the wall, and it is the one alert where that is not
        // acceptable.
        setAlerts(directive.alerts);
        break;

      case 'reassign':
        if (directive.dashboard_id && directive.dashboard_id !== dashboardId) {
          whenFree('reassign', directive, () => {
            forgetWander();
            window.location.assign(withBase(`/dashboards/${encodeURIComponent(directive.dashboard_id)}`));
          });
        }
        break;

      case 'home_return':
        // The screen's quiet spell changed in the admin (panels/registry.py).
        rt.homeAfterS = Number.isFinite(Number(directive.after_s)) ? Number(directive.after_s) : null;
        if (Array.isArray(directive.stay_open)) rt.homeStayOpen = directive.stay_open;
        break;

      case 'ignore_touch':
        // The screen's "Ignore touch" changed in the admin (#222).
        rt.ignoreTouch?.(Boolean(directive.on));
        break;

      case 'now_playing':
        // The screen's "Now Playing" switch changed in the admin (#202).
        setNowPlayingShown(directive.on);
        break;

      case 'open':
        // Something asked for by voice ("put the calendar on the kitchen
        // screen", backend voice/actions.py): the screen wakes and the window
        // face opens its own sheet for it (runtime/open-request.js).
        if (requestOpen(directive)) {
          activity?.touch?.();
          if (screensaver?.active) screensaver.exit({ via: 'open' });
          connection.noteActivity?.();
        }
        break;

      case 'close':
        // "Close that", said to this screen or its room (backend
        // voice/actions.py): the face closes the sheet that is open; with
        // none open nothing happens, and a resting screen is left resting.
        requestClose();
        break;

      case 'watch':
        // Video on this screen itself (#234, runtime/wall-watch.js): play
        // something here, or pause, stop, seek, set the volume of what plays.
        onWatchDirective(directive);
        break;

      case 'preview':
        // The admin's test of a face this screen shows only at some hours
        // (api/admin_test.py): the window board takes it (pages/window.js).
        window.dispatchEvent(new CustomEvent('homeframe-preview', { detail: directive }));
        break;

      case 'presence_reroute':
        // A person the resolver consults moved (#75's live half). Unlike
        // `reassign`, the destination is not taken from the directive: the
        // server's `/panel` 303 is the one authority on where a signed-in
        // phone belongs, and the id rides along only so a page already
        // showing the answer can drop it (rules/presence_switch.py).
        reroute.onDirective(directive);
        break;

      case 'screensaver':
        // The Pi agent drives the backlight; this drives the page. Both are
        // needed: a dark backlight over a live dashboard still burns CPU, and a
        // black div over a lit backlight is the wallpanel behavior FR-P-2
        // exists to replace.
        okWake.onDirective(directive);
        if (directive.state === 'off' || directive.state === false) {
          screensaver.exit({ via: 'directive' });
          screensaver.setDimmed?.(Boolean(directive.dimmed));
        }
        else {
          /* Never between a finger's down and up, nor mid-slide: the rest
           * lands a frame after the gesture (core/surface-manager.js). It
           * used to take the glass while a finger was on a sheet's row, and
           * the lift landed on the resting face. */
          cancelRest?.();
          cancelRest = rt.surfaces?.afterGesture
            ? rt.surfaces.afterGesture(() => {
              cancelRest = null;
              screensaver.enter({ mode: directive.mode, appearance: directive.appearance });
            })
            : (screensaver.enter({ mode: directive.mode, appearance: directive.appearance }), null);
        }
        break;

      case 'ha_status':
        // Pushed on both edges, because neither is derivable here. A house
        // that has stopped answering produces no state batches at all, so
        // waiting for the next one would mean waiting forever.
        setHaConnected(directive.connected);
        // Kept with the connection too: the next status event re-sends it, and
        // the hello's old value then flipped the strip back (a flap).
        connection.haConnected = Boolean(directive.connected);
        break;

      case 'language':
        // Its language changed on its admin page: switched where it stands,
        // no reload (runtime/screen-language.js).
        rt.relanguage?.(directive.locale);
        break;

      case 'frame':
      case 'brightness':
      case 'screen_power':
        // A Frame's commands, and the levels a Frame on a monitor with no
        // backlight to set draws itself (core/frame-bus.js, pages/frame.js).
        sendToFrame(directive);
        break;

      case 'page_rotation':
        // The screen's Rotation, turned in the browser (runtime/rotation.js):
        // at once, and kept for the next cold boot.
        applyRotation(directive.transform ?? null);
        connection.rememberRotation?.(directive.transform ?? null);
        break;

      case 'reload':
        // A text-size change: the new step goes into the cache the reload
        // boots from, so its first paint is not the old size.
        if (directive.text_size) connection.rememberTextSize?.(directive.text_size);
        reloader.schedule('directive', directive.by === 'person' ? { by: 'person' } : undefined);
        break;

      default:
        break;
    }
  });

  Object.assign(rt, { overlays, alarmRing });
}
