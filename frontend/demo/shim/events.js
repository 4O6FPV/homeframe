/**
 * The living house: things that happen to the demo house while somebody
 * watches (docs/DEMO.md, "In-browser demo", "The living house").
 *
 * Each event is what the real server pushes to a screen's socket when it
 * happens, so the screen answers it with its own parts (the attention card,
 * the timer's Stop, the note under the weather), never a picture of them:
 *
 *   doorbell  the doorbell pressed: the house alert the server raises on its own
 *             (moments/doorbell.py), with the front door's camera on its card
 *   timer     a Timer tile's Home Assistant timer running out (alerts/ha_timers.py)
 *   reminder  a calendar reminder: the house alert (captured), else a held message
 *   note      a note for the kitchen: the note under the weather and the
 *             announcement card over the board (tv/notes.py, alerts/house.py display)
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

/** The made-up front door camera the doorbell shows (pictures.js paints it). */
export const DOOR_CAMERA = 'front_door';

/**
 * The frames for one event: `[{ type, ... }]`, in order. `now` is the time in
 * ms; `notes` the notes the screen holds now (a new note joins them).
 */
export function eventFrames(name, { captured = null, notes = [], now = Date.now(), text = '' } = {}) {
  const real = captured?.[name];
  if (Array.isArray(real) && real.length && name !== 'note') return real;
  switch (name) {
    case 'doorbell':
      // The house alert the server raises when the doorbell is pressed, with the front door's camera (as captured).
      return [{ type: 'alerts', alerts: [houseAlert({
        key: 'doorbell', kind: 'doorbell', camera: DOOR_CAMERA, severity: 'warning',
        title: t('demo.event.doorbell.title'), message: t('demo.event.doorbell.message'),
      })] }];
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
    default:
      return [];
  }
}

/** The events a visitor can start, in the order the landing page offers them. */
export const EVENTS = ['doorbell', 'timer', 'music', 'night', 'reminder', 'note'];
