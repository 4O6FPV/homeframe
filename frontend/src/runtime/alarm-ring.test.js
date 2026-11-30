// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

import { getAlarms, resetAlarms, setAlarms } from '../core/alarms.js';
import { createAlarmRing, RING_EVENT, RING_GLOBAL, soundSettings } from './alarm-ring.js';

const ALARM = { id: 'work', label: 'Work', time: '06:30', days: [0, 1, 2, 3, 4], panels: ['bedside'], snooze_minutes: 7, sound: 'classic' };
const GYM = { id: 'gym', label: 'Gym', time: '06:45', days: [], panels: ['bedside'], snooze_minutes: 9, sound: 'gentle' };
const ring = (alarm_id, occurrence_at, panels = ['bedside']) => ({ alarm_id, occurrence_at, since: occurrence_at, snoozed_until: null, panels });
const body = (revision, ringing, alarms = [ALARM, GYM]) => ({ type: 'alarms', revision, now: Date.now(), alarms, upcoming: [], ringing });

function setup({ panelId = 'bedside', audible = true, api = {}, clock = () => Date.now() } = {}) {
  const sound = { start: vi.fn(async () => audible), stop: vi.fn(), prefetch: vi.fn(), playing: () => null };
  const wake = vi.fn();
  const notify = vi.fn();
  const target = new EventTarget();
  const events = [];
  target.addEventListener(RING_EVENT, (event) => events.push(event.detail.ringing));
  const ringer = createAlarmRing({
    panelId, api, wake, notify, sound, target, host: document.body, every: () => 0, cancel: () => {}, clock,
  });
  return { ringer, sound, wake, notify, target, events };
}

const view = () => document.querySelector('.hd-alarm-ring');
const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

afterEach(() => {
  resetAlarms();
  document.body.replaceChildren();
});

describe('an alarm ringing on this screen', () => {
  it('rings only on the panels it names', async () => {
    const { ringer, sound, target } = setup({ panelId: 'kitchen' });
    setAlarms(body(1, [ring('work', 1000)]));
    ringer.update(getAlarms());
    await flush();
    expect(view()).toBeNull();
    expect(sound.start).not.toHaveBeenCalled();
    expect(target[RING_GLOBAL]).toEqual([]);
  });

  it('shows the time and label full screen, wakes the glass, plays its sound and says so to the tablet', async () => {
    const { ringer, sound, wake, target, events } = setup();
    setAlarms(body(1, [ring('work', new Date(2026, 10, 2, 6, 30).getTime())]));
    ringer.update(getAlarms());
    await flush();
    expect(view().querySelector('.hd-alarm-ring__label').textContent).toBe('Work');
    expect(view().querySelector('.hd-alarm-ring__time span').textContent).toBe('6:30');
    expect(view().querySelector('[data-action="snooze"]').textContent).toBe('Snooze 7 min');
    expect(wake).toHaveBeenCalled();
    expect(sound.start).toHaveBeenCalledWith('classic', { rise: 60, volume: 0.8 });
    expect(target[RING_GLOBAL]).toEqual(['work']);
    expect(events).toEqual([['work']]);
  });

  it('isolates a right-to-left label: its own line reads its direction, the spoken name is wrapped', async () => {
    const { ringer } = setup();
    setAlarms(body(1, [ring('work', 1000)], [{ ...ALARM, label: 'עבודה (מוקדם)' }, GYM]));
    ringer.update(getAlarms());
    await flush();
    expect(view().querySelector('.hd-alarm-ring__label').getAttribute('dir')).toBe('auto');
    expect(view().getAttribute('aria-label')).toBe('Alarm: \u2068עבודה (מוקדם)\u2069');
  });

  it('claims nothing when the browser will not play the sound, so the tablet rings instead', async () => {
    const { ringer, target, events } = setup({ audible: false });
    setAlarms(body(1, [ring('work', 1000)]));
    ringer.update(getAlarms());
    await flush();
    expect(view()).not.toBeNull();
    expect(target[RING_GLOBAL]).toEqual([]);
    expect(events).toEqual([]);
  });

  it('shows the earliest of several and stacks the rest', async () => {
    const { ringer, sound } = setup();
    setAlarms(body(1, [ring('gym', 2000), ring('work', 1000)]));
    ringer.update(getAlarms());
    await flush();
    expect(view().dataset.alarm).toBe('work');
    expect(view().querySelectorAll('.hd-alarm-ring__other')).toHaveLength(1);
    expect(view().querySelector('.hd-alarm-ring__other span').textContent).toMatch(/Gym$/);
    expect(sound.start).toHaveBeenCalledTimes(1);
  });

  it('Snooze and Dismiss post, go silent at once, and take the reply as the state', async () => {
    const replies = [];
    const api = { alarmAction: vi.fn(async (id, action) => { replies.push([id, action]); return body(2, []); }) };
    const { ringer, sound, target, events } = setup({ api });
    setAlarms(body(1, [ring('work', 1000)]));
    ringer.update(getAlarms());
    await flush();
    view().querySelector('[data-action="snooze"]').click();
    // Gone before the reply.
    expect(view()).toBeNull();
    expect(sound.stop).toHaveBeenCalledWith('alarm');
    await flush();
    expect(api.alarmAction).toHaveBeenCalledWith('work', 'snooze');
    expect(getAlarms().revision).toBe(2);
    expect(target[RING_GLOBAL]).toEqual([]);
    expect(events).toEqual([['work'], []]);

    setAlarms(body(3, [ring('gym', 5000)]));
    ringer.update(getAlarms());
    await flush();
    view().querySelector('[data-action="dismiss"]').click();
    await flush();
    expect(replies).toEqual([['work', 'snooze'], ['gym', 'dismiss']]);
  });

  it('stops when another screen answers it (the push no longer lists it)', async () => {
    const { ringer, sound } = setup();
    setAlarms(body(1, [ring('work', 1000)]));
    ringer.update(getAlarms());
    await flush();
    setAlarms(body(2, []));
    ringer.update(getAlarms());
    expect(view()).toBeNull();
    expect(sound.stop).toHaveBeenCalled();
  });

  it('rings again, and says so, when the tap did not reach the server', async () => {
    const api = { alarmAction: vi.fn(async () => { throw Object.assign(new Error('down'), { status: 503 }); }) };
    const { ringer, notify, sound } = setup({ api });
    setAlarms(body(1, [ring('work', 1000)]));
    ringer.update(getAlarms());
    await flush();
    view().querySelector('[data-action="dismiss"]').click();
    expect(view()).toBeNull();
    await flush();
    await flush();
    expect(view()).not.toBeNull();
    expect(notify).toHaveBeenCalledWith(expect.stringMatching(/Could not/), 'warning');
    expect(sound.start).toHaveBeenCalledTimes(2);
  });

  it('plays the ring\'s own sound with the alarm\'s rise and volume', async () => {
    const { ringer, sound } = setup();
    const alarm = { ...ALARM, sound: 'chimes', sounds: ['robin', 'birdsong'], rise_seconds: 300, volume: 45 };
    setAlarms(body(1, [{ ...ring('work', 1000), sound: 'birdsong' }], [alarm, GYM]));
    ringer.update(getAlarms());
    await flush();
    expect(sound.start).toHaveBeenCalledWith('birdsong', { rise: 300, volume: 0.45 });
  });

  it('reads rise and volume as the contract bounds them', () => {
    expect(soundSettings({ rise_seconds: 0, volume: 100 })).toEqual({ rise: 0, volume: 1 });
    expect(soundSettings({})).toEqual({ rise: 60, volume: 0.8 });
    expect(soundSettings({ rise_seconds: 99999, volume: 'loud' })).toEqual({ rise: 1800, volume: 0.8 });
  });

  it('fetches the next ring\'s sound a while before it, once', () => {
    const now = Date.now();
    const { ringer, sound } = setup({ clock: () => now });
    const soon = { alarm_id: 'work', at: now + 3600_000, panels: ['bedside'], sound: 'robin' };
    const far = { alarm_id: 'gym', at: now + 10 * 3600_000, panels: ['bedside'], sound: 'piano' };
    setAlarms({ ...body(1, []), upcoming: [far] });
    ringer.update(getAlarms());
    expect(sound.prefetch).not.toHaveBeenCalled();
    setAlarms({ ...body(2, []), upcoming: [soon, far] });
    ringer.update(getAlarms());
    ringer.update(getAlarms());
    expect(sound.prefetch).toHaveBeenCalledTimes(1);
    expect(sound.prefetch).toHaveBeenCalledWith('robin');
  });

  it('a screen with no panel id fetches nothing ahead', () => {
    const now = Date.now();
    const { ringer, sound } = setup({ panelId: null, clock: () => now });
    setAlarms({ ...body(1, []), upcoming: [{ alarm_id: 'work', at: now + 60_000, panels: ['bedside'], sound: 'robin' }] });
    ringer.update(getAlarms());
    expect(sound.prefetch).not.toHaveBeenCalled();
  });
});
