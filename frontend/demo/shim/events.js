/**
 * The living house: things that happen to the demo house while somebody
 * watches (docs/DEMO.md, "In-browser demo", "The living house").
 *
 * Each event is what the real server pushes to a screen's socket when it
 * happens, so the screen answers it with its own parts (the attention card,
 * the timer's Stop, the note under the weather), never a picture of them:
 *
 *   doorbell  the doorbell pressed: the call the server rings the screens with
 *             on its own (moments/doorbell.py, intercom/calls.py `ring_door`),
 *             with the front door's camera on its card
 *   timer     a Timer tile's Home Assistant timer running out (alerts/ha_timers.py)
 *   reminder  a calendar reminder: the house alert (captured), else a held message
 *   note      a note for the kitchen: the note under the weather and the
 *             announcement card over the board (tv/notes.py, alerts/house.py display)
 *   weather   an official weather alert, made up: on the weather entity as the
 *             server puts it (standalone/weather_alerts.py), so the banner and
 *             the full text show, and on the attention card as a Severe one is
 *   dinner    Dinner's ready, pressed in the screen's menu (moments/dinner.py):
 *             no frame, the landing page presses it (ON_SCREEN below)
 *   chores    the family's chore chart, opened from the screen's menu
 *   morning   the board's morning brief, whatever the hour
 *   okwake    an ok-to-wake clock for a child's room (#136): the rest the
 *             server sends a screen with one (rules/screen.py), on a made-up
 *             schedule a visitor can watch through: the moon now, the sun
 *             coming up within a minute, the whole sun a minute later
 *
 * When the capture holds the real server's frames for an event (capture.json
 * `events`, tools/demo/capture.py), those are sent; otherwise they are made
 * here in the same shape. The words are the demo's (src/i18n/en/demo.json).
 */

import { t } from '../../src/core/i18n.js';
import '../words.js';

/** A house alert as the server sends it to the walls (alerts/house.py HouseAlert.to_wire). */
export function houseAlert({ key, title, message = '', kind = 'info', camera = null, severity = 'info', rooms = [] }) {
  return {
    rule_id: `house:${key}`,
    entity_id: '',
    text: title + (message ? ` — ${message}` : ''),
    name: title,
    severity,
    seconds: 0,
    kind,
    camera,
    key,
    rooms,
    action: null,
  };
}

/**
 * A sample official weather alert, in the shape the server puts on a weather
 * entity (standalone/weather_alerts.py `_WIRE`). Made up from end to end: no
 * such county, no such office, and the text says so.
 */
export function sampleWeatherAlert({ now = Date.now() } = {}) {
  const at = (hours) => new Date(now + hours * 3600_000).toISOString();
  return {
    id: 'demo-weather-alert',
    event: t('demo.event.weather.title'),
    headline: t('demo.event.weather.headline'),
    severity: 'severe',
    urgency: 'expected',
    certainty: 'likely',
    onset: at(0),
    until: at(3),
    sent: at(0),
    area: t('demo.event.weather.area'),
    sender: t('demo.event.weather.sender'),
    description: t('demo.event.weather.description'),
    instruction: t('demo.event.weather.instruction'),
  };
}

/** The made-up front door camera the doorbell shows (pictures.js paints it). */
export const DOOR_CAMERA = 'front_door';

/**
 * The doorbell's ring as the server sends it to a screen (intercom/calls.py
 * `view`, mode `doorbell`): a call from the door, with its camera. The demo
 * house has no Frigate, so nobody is named (`who`).
 */
export function doorbellRing({ id = 'demo-doorbell', now = Date.now() } = {}) {
  const place = t('demo.event.doorbell.place');
  return {
    id,
    role: 'callee',
    peer: { id: 'doorbell:event.front_door_doorbell', kind: 'doorbell', name: place, room: null },
    mode: 'doorbell',
    state: 'ringing',
    urgent: false,
    auto: false,
    reason: null,
    reply: null,
    started_ms: Math.round(now),
    answered_ms: null,
    max_seconds: 600,
    ring_seconds: 60,
    audio: 'native',
    video: { send: false, receive: false, upside_down: false },
    door: { place, camera: DOOR_CAMERA, who: null, by: null, test: false, silent: false, rings: 1 },
  };
}

/**
 * A sample ok-to-wake schedule, in the shape the server sends with a rest
 * (backend rules/okwake.py `schedule`): a night that began a minute ago and
 * ends between one and two minutes from `now`, so all three pictures pass
 * while somebody watches.
 */
export function sampleOkWake({ now = Date.now() } = {}) {
  const hhmm = (ms) => {
    const at = new Date(ms);
    return `${String(at.getHours()).padStart(2, '0')}:${String(at.getMinutes()).padStart(2, '0')}`;
  };
  const wake = hhmm(now + 2 * 60_000);
  return { weekday: wake, weekend: wake, start: hhmm(now - 60_000), almost_minutes: 1, ok_minutes: 5,
    stage: 'night', now };
}

/**
 * The frames for one event: `[{ type, ... }]`, in order. `now` is the time in
 * ms; `notes` the notes the screen holds now (a new note joins them).
 */
export function eventFrames(name, { captured = null, notes = [], now = Date.now(), text = '' } = {}) {
  const real = captured?.[name];
  if (Array.isArray(real) && real.length && name !== 'note') return real;
  switch (name) {
    case 'doorbell':
      // The call the server rings the screens with when the doorbell is pressed, with the front door's camera (as captured).
      return [{ type: 'intercom', call: doorbellRing({ now }) }];
    case 'timer':
      return [{ type: 'alerts', alerts: [houseAlert({
        key: 'ha-timer-kitchen', kind: 'timer', severity: 'warning',
        title: t('demo.event.timer.title'), message: t('demo.event.timer.message'),
      })] }];
    case 'reminder':
      // A message Home Assistant holds on the screens for a while (display_request "message").
      return [{ type: 'toast', title: t('demo.event.reminder.title'), message: t('demo.event.reminder.message'),
        seconds: 45, tone: 'info' }];
    case 'note': {
      const words = String(text || t('demo.event.note.default')).slice(0, 300);
      const note = { id: `demo-${Math.round(now)}`, text: words, created: now / 1000, expires: now / 1000 + 86_400 };
      return [
        { type: 'notes', notes: [...notes, note] },
        { type: 'toast', title: t('demo.event.note.title'), message: words, seconds: 20, tone: 'info' },
      ];
    }
    case 'weather': {
      // On the weather entity (the banner, the sheet's full text), and as the
      // server raises a Severe one on the attention card when the household asked.
      const alert = sampleWeatherAlert({ now });
      return [
        { type: 'weather_alerts', alerts: [alert] },
        { type: 'alerts', alerts: [houseAlert({
          key: 'weather-alert-demo', kind: 'weather', severity: 'warning',
          title: alert.event, message: alert.headline,
        })] },
      ];
    }
    case 'okwake':
      // The rest a screen with the clock is sent: a black page, and the clock's numbers for the picture over it.
      return [{ type: 'screensaver', state: 'on', mode: 'black', appearance: 'dark', okwake: sampleOkWake({ now }) }];
    default:
      return [];
  }
}

/** The events a visitor can start, in the order the landing page offers them. */
export const EVENTS = ['doorbell', 'dinner', 'chores', 'morning', 'timer', 'music', 'night', 'okwake', 'reminder', 'weather', 'note'];

/**
 * The ones a person starts on the screen itself, so the landing page does it
 * the way they would (landing.js `happen`) and no frame is sent: Dinner's ready
 * and Chores from the screen's menu, the morning as the board's own morning
 * brief (`?morning=1`, runtime/preview-pins.js).
 */
export const ON_SCREEN = ['dinner', 'chores', 'morning'];
