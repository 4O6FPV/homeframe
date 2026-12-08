// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

import { getAlarms, getLocalSnoozes, resetAlarms, setAlarms } from '../core/alarms.js';
import {
  ANSWERED_EVENT, ANSWERED_GLOBAL, createAlarmRing, LAST_KEY, RING_EVENT, RING_GLOBAL, SNOOZE_GLOBAL, soundSettings, unreachable, UNSENT_KEY,
} from './alarm-ring.js';

const ALARM = { id: 'work', label: 'Work', time: '06:30', days: [0, 1, 2, 3, 4], panels: ['bedside'], snooze_minutes: 7, sound: 'classic' };
const GYM = { id: 'gym', label: 'Gym', time: '06:45', days: [], panels: ['bedside'], snooze_minutes: 9, sound: 'gentle' };
const ring = (alarm_id, occurrence_at, panels = ['bedside']) => ({ alarm_id, occurrence_at, since: occurrence_at, snoozed_until: null, panels });
const body = (revision, ringing, alarms = [ALARM, GYM]) => ({ type: 'alarms', revision, now: Date.now(), alarms, upcoming: [], ringing });

/** The press time a call carried, checked to within a few ms: `body` stamps the server's
 * time with the real clock, so the page's skew can be a millisecond off the test clock. */
const pressedNear = (fn, action, at) => {
  const call = fn.mock.calls.filter(([, a]) => a === action).at(-1);
  expect(call).toBeTruthy();
  expect(Math.abs(call[2].at - at)).toBeLessThanOrEqual(5);
};

/** The page's offline store, in memory: what a reload would find. */
function memoryStorage() {
  const items = new Map();
  return {
    getItem: (key) => (items.has(key) ? items.get(key) : null),
    setItem: (key, value) => { items.set(key, String(value)); },
    removeItem: (key) => { items.delete(key); },
    items,
  };
}

function setup({ panelId = 'bedside', audible = true, api = {}, clock = () => Date.now(), storage = memoryStorage(), target = new EventTarget() } = {}) {
  const sound = { start: vi.fn(async () => audible), stop: vi.fn(), prefetch: vi.fn(), playing: () => null };
  const wake = vi.fn();
  const notify = vi.fn();
  const events = [];
  target.addEventListener(RING_EVENT, (event) => events.push(event.detail.ringing));
  const ticks = [];
  const ringer = createAlarmRing({
    panelId, api, wake, notify, sound, target, host: document.body, every: (fn) => { ticks.push(fn); return 0; }, cancel: () => {}, clock, storage,
  });
  return { ringer, sound, wake, notify, target, events, storage, tick: () => ticks.forEach((fn) => fn()) };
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
    let now = new Date(2026, 10, 2, 6, 30, 0, 500).getTime();
    const { ringer, sound, wake, target, events, tick } = setup({ clock: () => now });
    setAlarms(body(1, [ring('work', new Date(2026, 10, 2, 6, 30).getTime())]));
    ringer.update(getAlarms());
    await flush();
    expect(view().querySelector('.hd-alarm-ring__label').textContent).toBe('Work');
    expect(view().querySelector('.hd-alarm-ring__time span').textContent).toBe('6:30');
    // The time now, kept current: not the minute the alarm first rang (#86).
    now += 2 * 60_000;
    tick();
    expect(view().querySelector('.hd-alarm-ring__time span').textContent).toBe('6:32');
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
    expect(api.alarmAction).toHaveBeenCalledWith('work', 'snooze', { at: expect.any(Number) });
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

  it('shows a snoozed ring that came back at the time now, not its first minute', async () => {
    const now = new Date(2026, 10, 2, 12, 7).getTime();
    const { ringer } = setup({ clock: () => now });
    setAlarms(body(1, [{ ...ring('work', new Date(2026, 10, 2, 11, 58).getTime()), snoozed_until: now - 1000 }]));
    ringer.update(getAlarms());
    await flush();
    expect(view().querySelector('.hd-alarm-ring__time span').textContent).toBe('12:07');
  });

  it('rings again, and says so, when the server refuses the tap', async () => {
    const api = { alarmAction: vi.fn(async () => { throw Object.assign(new Error('no'), { status: 403 }); }) };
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

  it('tells an unreachable server from a refusal', () => {
    expect(unreachable({ status: 0, code: 'network' })).toBe(true);
    expect(unreachable({ status: 502 })).toBe(true);
    expect(unreachable(new Error('timeout'))).toBe(true);
    expect(unreachable({ status: 403 })).toBe(false);
    expect(unreachable({ status: 409 })).toBe(false);
  });

  it('a Dismiss with the server away stays dismissed and is sent, with its time, once it is back', async () => {
    let up = false;
    const now = 1_800_000_000_000;
    const api = {
      alarmAction: vi.fn(async () => {
        if (!up) throw Object.assign(new Error("Can't reach Homeframe"), { code: 'network', status: 0 });
        return body(2, []);
      }),
    };
    const { ringer, notify, sound, target, tick } = setup({ api, clock: () => now });
    setAlarms(body(1, [ring('work', now - 30_000)]));
    ringer.update(getAlarms());
    await flush();
    view().querySelector('[data-action="dismiss"]').click();
    await flush();
    await flush();
    // Offline: cleared here, nothing said, and not rung again by the stale state (#86).
    expect(view()).toBeNull();
    expect(notify).not.toHaveBeenCalled();
    expect(sound.start).toHaveBeenCalledTimes(1);
    expect(target[RING_GLOBAL]).toEqual([]);
    tick();
    await flush();
    expect(view()).toBeNull();
    expect(api.alarmAction).toHaveBeenCalledTimes(2);
    // Back: the kept tap goes, with the moment it was pressed, and the reply is the state.
    up = true;
    tick();
    await flush();
    await flush();
    expect(api.alarmAction).toHaveBeenCalledTimes(3);
    expect(api.alarmAction.mock.calls.at(-1).slice(0, 2)).toEqual(['work', 'dismiss']);
    pressedNear(api.alarmAction, 'dismiss', now);
    expect(getAlarms().revision).toBe(2);
    tick();
    await flush();
    expect(api.alarmAction).toHaveBeenCalledTimes(3);
    expect(view()).toBeNull();
  });

  it('a Snooze with the server away rings again here when it runs out, and the tablet is told', async () => {
    let now = 1_800_000_000_000;
    const api = { alarmAction: vi.fn(async () => { throw Object.assign(new Error('timeout'), { code: 'timeout', status: 0 }); }) };
    const { ringer, sound, target, tick } = setup({ api, clock: () => now });
    setAlarms(body(1, [ring('work', now - 30_000)]));
    ringer.update(getAlarms());
    await flush();
    view().querySelector('[data-action="snooze"]').click();
    await flush();
    await flush();
    expect(view()).toBeNull();
    // Snooze is 7 minutes for this alarm: the tablet's app sets its own alarm for it.
    expect(target[SNOOZE_GLOBAL]).toEqual([{ id: 'work', at: now + 7 * 60_000 }]);
    now += 6 * 60_000;
    tick();
    await flush();
    expect(view()).toBeNull();
    now += 60_000;
    tick();
    await flush();
    expect(view()).not.toBeNull();
    expect(sound.start).toHaveBeenCalledTimes(2);
    expect(target[SNOOZE_GLOBAL]).toEqual([]);
    pressedNear(api.alarmAction, 'snooze', 1_800_000_000_000);
  });

  it('a push from the server lets a kept tap through at once', async () => {
    let up = false;
    const now = 1_800_000_000_000;
    const api = {
      alarmAction: vi.fn(async () => {
        if (!up) throw Object.assign(new Error('down'), { status: 502 });
        return body(5, []);
      }),
    };
    const { ringer } = setup({ api, clock: () => now });
    setAlarms(body(1, [ring('work', now)]));
    ringer.update(getAlarms());
    await flush();
    view().querySelector('[data-action="dismiss"]').click();
    await flush();
    await flush();
    up = true;
    // An older-looking state arrives first (the server's heartbeat): the ring stays answered.
    setAlarms(body(2, [ring('work', now)]));
    ringer.update(getAlarms());
    expect(view()).toBeNull();
    await flush();
    await flush();
    expect(getAlarms().revision).toBe(5);
    expect(view()).toBeNull();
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

  // --- #97: the offline snooze survives a reload; a native answer is not rung --

  it('an offline board snooze survives a reload, still held, told and sent', async () => {
    let now = 1_800_000_000_000;
    let up = false;
    const api = {
      alarmAction: vi.fn(async () => {
        if (!up) throw Object.assign(new Error('timeout'), { code: 'timeout', status: 0 });
        return { ...body(4, [{ ...ring('work', now - 30_000), snoozed_until: now + 7 * 60_000 }]) };
      }),
    };
    const storage = memoryStorage();
    const first = setup({ api, clock: () => now, storage });
    setAlarms(body(1, [ring('work', now - 30_000)]));
    first.ringer.update(getAlarms());
    await flush();
    view().querySelector('[data-action="snooze"]').click();
    await flush();
    await flush();
    const pressed = now;
    expect(JSON.parse(storage.getItem(`${UNSENT_KEY}bedside`))).toEqual([
      { id: 'work', action: 'snooze', at: pressed, pressed, until: pressed + 7 * 60_000 },
    ]);
    expect(getLocalSnoozes()).toEqual([{ id: 'work', until: pressed + 7 * 60_000 }]);

    // The reload: a new page, no alarms state yet (the server is away), the same store.
    first.ringer.destroy();
    resetAlarms();
    document.body.replaceChildren();
    now += 60_000;
    const second = setup({ api, clock: () => now, storage });
    expect(second.target[SNOOZE_GLOBAL]).toEqual([{ id: 'work', at: pressed + 7 * 60_000 }]);
    expect(getLocalSnoozes()).toEqual([{ id: 'work', until: pressed + 7 * 60_000 }]);
    // The stale state the server comes back with does not ring through the snooze.
    setAlarms(body(1, [ring('work', pressed - 30_000)]));
    second.ringer.update(getAlarms());
    await flush();
    expect(view()).toBeNull();

    // Back: the kept tap goes with the moment it was pressed, and the store empties.
    up = true;
    second.tick();
    await flush();
    await flush();
    expect(api.alarmAction).toHaveBeenLastCalledWith('work', 'snooze', { at: pressed });
    expect(storage.getItem(`${UNSENT_KEY}bedside`)).toBeNull();
    expect(second.target[SNOOZE_GLOBAL]).toEqual([]);
    expect(getLocalSnoozes()).toEqual([]);
    expect(view()).toBeNull();
  });

  it('drops a kept tap that is too old or malformed', () => {
    const now = 1_800_000_000_000;
    const storage = memoryStorage();
    storage.setItem(`${UNSENT_KEY}bedside`, JSON.stringify([
      { id: 'work', action: 'snooze', at: 1, pressed: now - 13 * 3600_000, until: now + 60_000 },
      { id: 'gym', action: 'explode', at: 1, pressed: now },
      'nonsense',
    ]));
    const { target } = setup({ clock: () => now, storage });
    expect(target[SNOOZE_GLOBAL]).toEqual([]);
    expect(storage.getItem(`${UNSENT_KEY}bedside`)).toBeNull();

    storage.setItem(`${UNSENT_KEY}bedside`, '{not json');
    expect(() => setup({ clock: () => now, storage })).not.toThrow();
  });

  it('does not ring an alarm the tablet answered while its press is on the way', async () => {
    const now = 1_800_000_000_000;
    const target = new EventTarget();
    // The app said so on the page's load, before the server came back.
    target[ANSWERED_GLOBAL] = ['work'];
    const { ringer, sound } = setup({ clock: () => now, target });
    // Reconnect: the server has not heard the queued dismiss yet and says it rings.
    setAlarms(body(1, [ring('work', now - 60_000)]));
    ringer.update(getAlarms());
    await flush();
    expect(view()).toBeNull();
    expect(sound.start).not.toHaveBeenCalled();

    // The press landed and the app cleared its list; the server's state is the truth again.
    setAlarms(body(2, []));
    target[ANSWERED_GLOBAL] = [];
    target.dispatchEvent(new CustomEvent(ANSWERED_EVENT));
    await flush();
    expect(view()).toBeNull();

    // A later ring of the same alarm, not answered: rings.
    setAlarms(body(3, [ring('work', now + 86_400_000 - 60_000)]));
    ringer.update(getAlarms());
    await flush();
    expect(view()).not.toBeNull();
  });

  it('stops ringing at once when the tablet answers natively', async () => {
    const now = 1_800_000_000_000;
    const target = new EventTarget();
    const { ringer } = setup({ clock: () => now, target });
    setAlarms(body(1, [ring('work', now - 60_000)]));
    ringer.update(getAlarms());
    await flush();
    expect(view()).not.toBeNull();
    target[ANSWERED_GLOBAL] = ['work'];
    target.dispatchEvent(new CustomEvent(ANSWERED_EVENT));
    expect(view()).toBeNull();
  });
});

describe('an alarm with the server away (#134)', () => {
  const T = 1_800_000_000_000;
  /** A body stamped on the server's clock at `stamp`, naming `work` next at `at`. */
  const away = (stamp, at, { revision = 1, ringing = [] } = {}) => ({
    type: 'alarms', revision, now: stamp, alarms: [ALARM, GYM], ringing,
    upcoming: [{ alarm_id: 'work', at, panels: ['bedside'], sound: 'classic' }],
  });

  it('rings by itself once the time has passed with no word from the server', async () => {
    let now = T;
    const { sound, target, tick } = setup({ clock: () => now });
    setAlarms(away(T, T + 60_000), T);
    tick();
    await flush();
    expect(view()).toBeNull();
    // Due, but the server's push may be on its way: not yet.
    now = T + 65_000;
    tick();
    await flush();
    expect(view()).toBeNull();
    now = T + 81_000;
    tick();
    await flush();
    expect(view()?.dataset.alarm).toBe('work');
    expect(sound.start).toHaveBeenCalledWith('classic', { rise: 60, volume: 0.8 });
    expect(target[RING_GLOBAL]).toEqual(['work']);
  });

  it('does not ring by itself when the server has spoken since (it rang, or it skipped)', async () => {
    let now = T;
    const { tick } = setup({ clock: () => now });
    setAlarms(away(T, T + 60_000), T);
    // The server's later word: the occurrence passed (skipped), the next is tomorrow.
    setAlarms(away(T + 61_000, T + 86_400_000, { revision: 2 }), T + 61_000);
    now = T + 120_000;
    tick();
    await flush();
    expect(view()).toBeNull();
  });

  it('gives up after the ring window, as the server does', async () => {
    let now = T;
    const { tick } = setup({ clock: () => now });
    setAlarms(away(T, T + 60_000), T);
    now = T + 60_000 + 31 * 60_000;
    tick();
    await flush();
    expect(view()).toBeNull();
  });

  it('a ring snoozed here rings again even past 30 minutes from its time, and then has its own 30 (#151)', async () => {
    let now = T;
    const api = { alarmAction: vi.fn(async () => { throw Object.assign(new Error("Can't reach Homeframe"), { status: 0 }); }) };
    const { tick } = setup({ api, clock: () => now });
    setAlarms(away(T, T + 60_000), T);
    now = T + 60_000 + 25 * 60_000;
    tick();
    await flush();
    view().querySelector('[data-action="snooze"]').click();
    await flush();
    await flush();
    expect(view()).toBeNull();
    // 7 minutes on: 32 minutes after the alarm's time, past the occurrence's window.
    now += 7 * 60_000 + 1000;
    tick();
    await flush();
    expect(view()?.dataset.alarm).toBe('work');
    // Unanswered, it ends 30 minutes after it rang again, as the server's does.
    now += 29 * 60_000;
    tick();
    await flush();
    expect(view()?.dataset.alarm).toBe('work');
    now += 2 * 60_000;
    tick();
    await flush();
    expect(view()).toBeNull();
  });

  it('a Dismiss on a ring it started is kept and sent when the server is back, and the server\'s state wins', async () => {
    let now = T;
    let up = false;
    const api = {
      alarmAction: vi.fn(async () => {
        if (!up) throw Object.assign(new Error("Can't reach Homeframe"), { status: 0 });
        return away(now, T + 86_400_000, { revision: 3 });
      }),
    };
    const { tick } = setup({ api, clock: () => now });
    setAlarms(away(T, T + 60_000), T);
    now = T + 90_000;
    tick();
    await flush();
    view().querySelector('[data-action="dismiss"]').click();
    await flush();
    await flush();
    expect(view()).toBeNull();
    now += 5_000;
    tick();
    await flush();
    expect(view()).toBeNull();
    // Back: the server rang it late on its restart; the kept press goes with its time.
    up = true;
    tick();
    await flush();
    await flush();
    const call = api.alarmAction.mock.calls.at(-1);
    expect(call.slice(0, 2)).toEqual(['work', 'dismiss']);
    expect(getAlarms().revision).toBe(3);
    tick();
    await flush();
    expect(view()).toBeNull();
  });

  it('an answer does not hide the ring of a server that restarted and counts again from lower', async () => {
    const now = T + 120_000;
    const api = { alarmAction: vi.fn(async () => { throw Object.assign(new Error('gone'), { status: 409 }); }) };
    const { ringer } = setup({ api, clock: () => now });
    setAlarms(away(T, T + 60_000, { revision: 5, ringing: [ring('work', T + 60_000)] }), T);
    ringer.update(getAlarms());
    await flush();
    view().querySelector('[data-action="dismiss"]').click();
    await flush();
    await flush();
    expect(view()).toBeNull();
    // Restarted: its revision starts over, its stamp is later, and it rings the alarm.
    setAlarms(away(T + 110_000, T + 86_400_000, { revision: 1, ringing: [ring('work', T + 60_000)] }), T + 110_000);
    ringer.update(getAlarms());
    await flush();
    expect(view()?.dataset.alarm).toBe('work');
  });

  it('a page loaded again with the server away keeps the last alarms and still rings', async () => {
    let now = T;
    const storage = memoryStorage();
    const first = setup({ clock: () => now, storage });
    setAlarms(away(T, T + 60_000), T);
    expect(storage.items.has(`${LAST_KEY}bedside`)).toBe(true);
    first.ringer.destroy();
    // The browser restarted: a fresh page, nothing heard from the server.
    resetAlarms();
    now = T + 90_000;
    const second = setup({ clock: () => now, storage });
    expect(getAlarms().upcoming).toHaveLength(1);
    second.tick();
    await flush();
    expect(view()?.dataset.alarm).toBe('work');
  });

  it('a kept ring that has long ended on the server is not rung again after a reload', async () => {
    const storage = memoryStorage();
    const old = Date.now() - 2 * 3600_000;
    storage.setItem(`${LAST_KEY}bedside`, JSON.stringify({
      body: { revision: 4, now: old, alarms: [ALARM], upcoming: [], ringing: [ring('work', old)] },
      skew: 0,
      saved: Date.now() - 2 * 3600_000,
    }));
    const { tick } = setup({ storage });
    expect(getAlarms().revision).toBe(4);
    expect(getAlarms().ringing).toEqual([]);
    tick();
    await flush();
    expect(view()).toBeNull();
  });
});

describe('an alarm with the server away for days (#187)', () => {
  const T = Date.UTC(2026, 10, 2, 5, 0);
  const DAY = 86_400_000;
  const DAILY = { ...ALARM, id: 'daily', days: [0, 1, 2, 3, 4, 5, 6], enabled: true };

  it('rings each morning from its rule, and a Dismiss one day does not hush the next', async () => {
    let now = T;
    const api = { alarmAction: vi.fn(async () => { throw Object.assign(new Error("Can't reach Homeframe"), { status: 0 }); }) };
    const { tick } = setup({ api, clock: () => now });
    setAlarms({
      type: 'alarms', revision: 1, now: T, zone: 'UTC', covered_ms: 2 * DAY, alarms: [DAILY], ringing: [],
      upcoming: [{ alarm_id: 'daily', at: T + 90 * 60_000, panels: ['bedside'], sound: 'classic' }],
    }, T);
    now = T + 3 * DAY + 90 * 60_000 + 30_000;
    tick();
    await flush();
    expect(view()?.dataset.alarm).toBe('daily');
    view().querySelector('[data-action="dismiss"]').click();
    await flush();
    await flush();
    expect(view()).toBeNull();
    now += DAY;
    tick();
    await flush();
    expect(view()?.dataset.alarm).toBe('daily');
  });
});
