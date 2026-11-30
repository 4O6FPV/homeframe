import type { ContextRule } from '../../api';
import { emptyCameraWatch, emptyRule } from './model';

/**
 * The shapes a house actually wants, as full valid rules. Each lands in the
 * editor with only the trigger (and, for a camera, which camera) left to fill
 * in — the asymmetry between the doorbell and the motion sensor is baked in
 * here, because it is the whole reason the per-rule override exists: a
 * doorbell overrides quiet hours, motion does not.
 *
 * The later six reach the whole house rather than one panel: the camera rule
 * (rules/camera.py), and the alert, note and morning-brief actions
 * (rules/outputs.py), which land on the walls and the TVs alike.
 */
export function presets(firstBoard: string | null): { label: string; build: () => ContextRule }[] {
  return [
    {
      label: 'Doorbell → show the camera',
      build: () => ({
        ...emptyRule(),
        name: 'Doorbell shows the camera',
        trigger: { type: 'entity_state', entity_id: null, to: 'on' },
        action: {
          type: 'popup_widget',
          widget: { type: 'camera', config: {} },
          duration: 45,
          dismiss_on: 'tap',
        },
        scope: { kind: 'global' },
        // A doorbell at 3am is worth waking for.
        quiet_hours: { start: '22:00', end: '07:00', override: true },
        cooldown: 15,
        priority: 10,
      }),
    },
    {
      label: 'Motion → wake the screen',
      build: () => ({
        ...emptyRule(),
        name: 'Motion wakes the screen',
        trigger: { type: 'entity_state', entity_id: null, to: 'on' },
        action: { type: 'wake_screen' },
        // The screen in the room the motion is in, not every screen in the house.
        scope: { kind: 'occupied-room' },
        // Motion at 3am is not worth waking for.
        quiet_hours: { start: '22:00', end: '07:00', override: false },
        cooldown: 30,
        priority: 0,
      }),
    },
    {
      label: 'Bedtime → the night screen',
      build: () => ({
        ...emptyRule(),
        name: 'Bedtime shows the night screen',
        trigger: { type: 'entity_state', entity_id: null, to: 'on' },
        action: { type: 'set_screensaver', label: 'night' },
        scope: { kind: 'global' },
        cooldown: 60,
        priority: 5,
      }),
    },
    {
      label: 'Someone home → a board',
      build: () => ({
        ...emptyRule(),
        name: 'Someone home switches the board',
        trigger: { type: 'presence', entity_id: null, to: 'home' },
        action: { type: 'switch_dashboard', dashboard_id: firstBoard },
        scope: { kind: 'global' },
        cooldown: 60,
        priority: 5,
      }),
    },
    {
      label: 'Quiet hours → dim the screens',
      build: () => ({
        ...emptyRule(),
        name: 'Quiet hours dim the screens',
        trigger: { type: 'entity_state', entity_id: null, to: 'on' },
        action: { type: 'set_screensaver', label: 'black' },
        scope: { kind: 'global' },
        quiet_hours: { start: '22:00', end: '07:00', override: false },
        cooldown: 300,
        priority: 0,
      }),
    },
    {
      // The camera rule (rules/camera.py): it lands with every gate on its
      // default and every extra off; the cameras are the one thing to pick.
      label: 'Person at a camera → show it where people are',
      build: () => ({
        ...emptyRule(),
        name: 'Someone at a camera shows it where people are',
        trigger: { type: 'frigate', entity_id: null, to: null },
        action: { type: 'camera_alert' },
        scope: { kind: 'occupied-room' },
        camera: emptyCameraWatch(),
        cooldown: 60,
        priority: 10,
      }),
    },
    {
      label: 'Package delivered → note on screens',
      build: () => ({
        ...emptyRule(),
        name: 'A delivered package leaves a note',
        // Whatever says a parcel arrived: a camera's package sensor, a carrier's.
        trigger: { type: 'entity_state', entity_id: null, to: 'on' },
        action: { type: 'note', message: 'A package was delivered', hours: 6 },
        scope: { kind: 'global' },
        cooldown: 600,
      }),
    },
    {
      label: 'Door or garage open after dark → alert',
      build: () => ({
        ...emptyRule(),
        name: 'Open after dark raises an alert',
        trigger: { type: 'entity_state', entity_id: null, to: 'open', for_seconds: 120 },
        // Home Assistant's own sun: dark is "below the horizon".
        conditions: [{ type: 'entity_state', entity_id: 'sun.sun', state: 'below_horizon' }],
        action: { type: 'house_alert', title: 'Left open after dark', message: '', kind: 'info', seconds: 900 },
        scope: { kind: 'global' },
        cooldown: 900,
        priority: 5,
      }),
    },
    {
      label: 'Appliance finished → note on every screen',
      build: () => ({
        ...emptyRule(),
        name: 'A finished appliance leaves a note',
        // A power sensor dropping to idle, and staying there: a wash pauses
        // between cycles, so two minutes under the line is "done".
        trigger: { type: 'entity_state', entity_id: null, to: null, below: 5, for_seconds: 120 },
        action: { type: 'note', message: 'The machine is done', hours: 4 },
        scope: { kind: 'global' },
        cooldown: 600,
      }),
    },
    {
      label: 'Pet outside too long → alert',
      build: () => ({
        ...emptyRule(),
        name: 'A pet outside too long raises an alert',
        trigger: { type: 'entity_state', entity_id: null, to: 'on', for_seconds: 1200 },
        action: { type: 'house_alert', title: 'Still outside', message: '', kind: 'dogs', seconds: 900 },
        scope: { kind: 'global' },
        cooldown: 1800,
        priority: 5,
      }),
    },
    {
      label: 'First person up → morning brief',
      build: () => ({
        ...emptyRule(),
        name: 'The first one up gets the morning brief',
        trigger: { type: 'entity_state', entity_id: null, to: 'on' },
        // Mornings only, and once: the cooldown outlasts the morning.
        conditions: [{ type: 'time_window', after: '05:00', before: '10:00' }],
        action: { type: 'morning_brief' },
        scope: { kind: 'global' },
        cooldown: 12 * 3600,
      }),
    },
  ];
}
