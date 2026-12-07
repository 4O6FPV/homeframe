// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { isNightFor, nextEventLine, splitClock, tileValue, weatherLine } from './window.js';
import { shadeForLuminance } from '../runtime/backgrounds.js';
import { readRuntimeCss, resolveWindowTokens } from '../../tools/runtime-css.mjs';
import { _resetSurfaceManager } from '../core/surface-manager.js';
import { pinClock } from '../../test-clock.js';

// One arbiter per test (core/surface-manager.js): a board a test leaves open must not stand in front of the next.
beforeEach(() => _resetSurfaceManager());
// The day face. The window is night from 23:00 and the morning brief from 05:00
// by the clock, so a test that mounts it without a time rendered the night face
// every evening (five of these, 2026-11-27). Tests about night or the morning
// set their own time over this one.
beforeEach(() => pinClock('2026-10-28T14:00:00'));

describe('the glance', () => {
  it('splits a 12-hour clock into time and suffix, and leaves a 24-hour clock whole', () => {
    expect(splitClock('5:40 PM')).toEqual(['5:40', 'PM']);
    expect(splitClock('5:40 p.m.')).toEqual(['5:40', 'PM']);
    expect(splitClock('17:40')).toEqual(['17:40', '']);
  });

  it('says the weather and the next rain in one line', () => {
    const now = new Date('2026-10-27T17:40:00');
    const state = { state: 'partlycloudy', attributes: { temperature: 54.2 } };
    const hourly = [
      { datetime: '2026-10-27T18:00:00', condition: 'partlycloudy' },
      { datetime: '2026-10-27T20:00:00', condition: 'rainy' },
    ];
    expect(weatherLine(state, hourly, now)).toMatch(/^54°, partly cloudy · rain from 8/);
    expect(weatherLine({ state: 'rainy', attributes: { temperature: 50 } }, hourly, now)).toBe('50°, rain');
    expect(weatherLine({ state: 'unavailable' }, [], now)).toBe('');
  });

  it('names the next thing today, or tomorrow, and nothing further out', () => {
    const now = new Date('2026-10-27T17:40:00');
    const trash = { summary: 'TAKE TRASH OUT!!!', start: { dateTime: '2026-10-27T20:00:00' }, end: { dateTime: '2026-10-27T20:30:00' } };
    const work = { summary: 'Sam working', start: { dateTime: '2026-10-28T08:00:00' }, end: { dateTime: '2026-10-28T17:00:00' } };
    const past = { summary: 'Earlier', start: { dateTime: '2026-10-27T08:00:00' }, end: { dateTime: '2026-10-27T09:00:00' } };
    expect(nextEventLine([work, trash, past], now)).toMatch(/^TAKE TRASH OUT at 8/);
    expect(nextEventLine([work], now)).toMatch(/^Tomorrow: Sam working at 8/);
    expect(nextEventLine([{ summary: 'Far', start: { date: '2026-11-03' }, end: { date: '2026-11-04' } }], now)).toBe('');
  });
});

describe('the tiles', () => {
  const states = {
    'light.a': { state: 'on', attributes: { brightness: 43 } },
    'light.b': { state: 'on', attributes: { brightness: 43 } },
    'light.c': { state: 'off', attributes: {} },
    'cover.x': { state: 'open', attributes: {} },
    'cover.y': { state: 'closed', attributes: {} },
    'media_player.k': { state: 'playing', attributes: { media_title: '500 Miles High' } },
    'fan.f': { state: 'on', attributes: { percentage: 33, percentage_step: 16.666 } },
  };

  it('a light tile is the lit lights\' average level', () => {
    expect(tileValue({ kind: 'light', entities: ['light.a', 'light.b', 'light.c'] }, states))
      .toEqual({ value: '17', unit: '%', on: true, bar: 17 });
    expect(tileValue({ kind: 'light', entities: ['light.c'] }, states)).toEqual({ value: 'Off' });
  });

  it('blinds count what is open; media says what is playing; a fan its speed', () => {
    expect(tileValue({ kind: 'cover', entities: ['cover.x', 'cover.y'] }, states).value).toBe('1 open');
    expect(tileValue({ kind: 'media', entity: 'media_player.k' }, states)).toEqual({ value: '500 Miles High', on: true });
    expect(tileValue({ kind: 'fan', entity: 'fan.f' }, states).value).toBe('Speed 2');
  });

  it('a soundbar on the TV input is TV sound, unlit, and is not music for other rooms', () => {
    const tvSound = { state: 'playing', attributes: { media_title: 'TV Audio', app_id: 'com.sonos.tv', friendly_name: 'Living room' } };
    const st = { 'media_player.lr': tvSound, 'media_player.k': { state: 'idle', attributes: {} } };
    const speakers = ['media_player.lr', 'media_player.k'];
    expect(tileValue({ kind: 'media', entity: 'media_player.lr' }, st, { speakers })).toEqual({ value: 'TV sound' });
    expect(tileValue({ kind: 'media', entity: 'media_player.k' }, st, { speakers }).value).toBe('Ready');
    // A TV tile is not a speaker: an app playing on it is its title.
    const tv = { 'media_player.tv': { state: 'playing', attributes: { media_title: 'Plex', app_id: 'com.plexapp.android' } } };
    expect(tileValue({ kind: 'media', entity: 'media_player.tv' }, tv, { speakers }).value).toBe('Plex');
  });

  it('a blind being trimmed is still open: the count follows positions, not the moving word', () => {
    const moving = {
      'cover.a': { state: 'closing', attributes: { current_position: 62 } },
      'cover.b': { state: 'opening', attributes: { current_position: 70 } },
      'cover.c': { state: 'closed', attributes: { current_position: 0 } },
    };
    expect(tileValue({ kind: 'cover', entities: ['cover.a', 'cover.b', 'cover.c'] }, moving).value).toBe('2 open');
  });
});

describe('the shade behind the words', () => {
  it('is light on a dark photo and deep on a bright one', () => {
    expect(shadeForLuminance(0)).toBe(0.2);
    expect(shadeForLuminance(1)).toBe(0.7);
    expect(shadeForLuminance(0.5)).toBe(0.45);
  });

  it('is deeper on a busy photo than its brightness alone asks, and never hides the photo', () => {
    // Stained glass: medium on average, every cell light against dark.
    expect(shadeForLuminance(0.5, 0.25)).toBe(0.65);
    expect(shadeForLuminance(0.5, 0.25)).toBeGreaterThan(shadeForLuminance(0.5));
    expect(shadeForLuminance(1, 0.5)).toBe(0.75);
  });
});

describe('the tablet resting while the TV plays', () => {
  it('brings the clock and the day back over the photo when the stage fades', () => {
    const css = readRuntimeCss();
    // Hidden once the stage is in (.3 s), not at once: a wake showed the bare photo for a frame.
    expect(css).toMatch(/\.hd-win\.is-media > \.hd-win__top, \.hd-win\.is-media > \.hd-win__tiles \{ visibility: hidden; transition: visibility 0s \.3s; \}/);
    expect(css).toMatch(/:root\.hd-rest-window \.hd-win\.is-media > \.hd-win__top \{ visibility: visible; transition: none; \}/);
  });

  it("never squeezes the remote's rows into each other", () => {
    const css = readRuntimeCss();
    expect(css).toMatch(/\.hd-win__tv > \* \{ flex-shrink: 0; \}/);
  });
});

describe('night', () => {
  const config = { night: { entity: 'input_select.sleep_state', states: ['drowsy', 'asleep'] } };
  it('follows the sleep state when it says night, else the clock window', () => {
    const evening = new Date('2026-10-27T21:30:00');
    expect(isNightFor(config, { 'input_select.sleep_state': { state: 'asleep' } }, evening)).toBe(true);
    expect(isNightFor(config, { 'input_select.sleep_state': { state: 'awake' } }, evening)).toBe(false);
    expect(isNightFor(config, { 'input_select.sleep_state': { state: 'awake' } }, new Date('2026-10-28T01:28:00'))).toBe(true);
    expect(isNightFor({}, {}, new Date('2026-10-28T12:00:00'))).toBe(false);
  });

  it('is night while the admin previews it, and day again after', async () => {
    const { previewNight } = await import('./window-day.js');
    const noon = new Date('2026-10-28T12:00:00');
    previewNight(60, noon.getTime());
    expect(isNightFor({}, {}, noon)).toBe(true);
    expect(isNightFor({}, {}, new Date(noon.getTime() + 61_000))).toBe(false);
    previewNight(0);
    expect(isNightFor({}, {}, noon)).toBe(false);
  });
});

describe('a timer tile', () => {
  it('offers to start when idle and counts down when running', () => {
    expect(tileValue({ kind: 'timer', entity: 'timer.t' }, { 'timer.t': { state: 'idle', attributes: {} } }).value).toBe('Start');
    // No finish time: what Home Assistant says is left.
    expect(tileValue({ kind: 'timer', entity: 'timer.t' }, { 'timer.t': { state: 'active', attributes: { remaining: '0:04:12' } } }))
      .toEqual({ value: '4:12', on: true, ticking: true });
    // With one, counted from it: `remaining` stays at the duration it started
    // with, and the kitchen's tile said 01:00 for the whole minute (2026-11-27).
    const now = Date.parse('2026-11-27T03:40:00Z');
    const running = { state: 'active', attributes: { remaining: '0:01:00', finishes_at: '2026-11-27T03:40:37Z' } };
    expect(tileValue({ kind: 'timer', entity: 'timer.t' }, { 'timer.t': running }, { now }).value).toBe('0:37');
    expect(tileValue({ kind: 'timer', entity: 'timer.t' }, { 'timer.t': { state: 'paused', attributes: { remaining: '0:00:20' } } }).value)
      .toBe('Paused 0:20');
  });
});

describe('what the window asks the server for', () => {
  it('names its locks, people, weather and night entity with the keys the board index reads', async () => {
    const { collectEntityIds } = await import('../runtime/renderer.js');
    const ids = collectEntityIds({
      type: 'window',
      config: {
        tiles: [{ kind: 'light', entities: ['light.a'] }],
        weather: { entity: 'weather.forecast_home' },
        locks: { entities: ['lock.front_door_lock'] },
        people: { entities: ['person.alex'] },
        night: { entity: 'input_select.sleep_state' },
      },
    });
    for (const id of ['light.a', 'weather.forecast_home', 'lock.front_door_lock', 'person.alex', 'input_select.sleep_state']) {
      expect(ids).toContain(id);
    }
  });
});

describe('the room sheet', () => {
  it('opens on a light tile with every light, its switch, the scenes and the blinds', async () => {
    const { default: widget } = await import('./window.js');
    const calls = [];
    const states = {
      'light.kitchen_bar': { state: 'on', attributes: { brightness: 43, friendly_name: 'Kitchen Bar lights' } },
      'light.kitchen_pendant': { state: 'off', attributes: { friendly_name: 'Kitchen Pendant' } },
      'cover.side_left': { state: 'open', attributes: { current_position: 53, friendly_name: 'Side left' } },
    };
    const ctx = {
      states,
      config: {
        tiles: [
          { kind: 'light', label: 'Kitchen lights', entities: ['light.kitchen_bar', 'light.kitchen_pendant'] },
          { kind: 'cover', label: 'Blinds', entities: ['cover.side_left'] },
        ],
        scenes: [{ entity: 'scene.kitchen_relax', label: 'Relax' }],
      },
      callService: (domain, service, opts) => calls.push([domain, service, opts]),
      api: {},
    };
    const root = widget.render(ctx);
    document.body.append(root);
    root.querySelector('.hd-win__tile--light').click();

    const sheet = root.querySelector('.hd-win__sheet');
    expect(sheet.classList.contains('is-split')).toBe(true);
    const names = [...sheet.querySelectorAll('.hd-win__row-name')].map((n) => n.textContent);
    expect(names).toEqual(['Bar lights', 'Pendant', 'Side left']);
    expect([...sheet.querySelectorAll('.hd-win__row-level')].map((n) => n.textContent)).toEqual(['17%', 'Off', '53%']);
    expect(sheet.querySelector('.hd-win__switch').classList.contains('is-on')).toBe(true);

    sheet.querySelectorAll('.hd-win__switch')[1].click();
    [...sheet.querySelectorAll('.hd-win__chip')].find((c) => c.textContent === 'Relax').click();
    [...sheet.querySelectorAll('.hd-win__chip')].find((c) => c.textContent === 'Close all').click();
    expect(calls.map(([d, s, o]) => [d, s, o.target.entity_id])).toEqual([
      ['light', 'toggle', 'light.kitchen_pendant'],
      ['scene', 'turn_on', 'scene.kitchen_relax'],
      ['cover', 'close_cover', ['cover.side_left']],
    ]);

    // A state batch repaints the open room. A room is a page (its rows open a
    // second level): the margin around it is not a way out, its close is.
    widget.update(root, { ...ctx, states: { ...states, 'light.kitchen_pendant': { state: 'on', attributes: { brightness: 255 } } } });
    expect(sheet.querySelectorAll('.hd-win__switch')[1].classList.contains('is-on')).toBe(true);
    expect(root.querySelector('.hd-win__overlay').classList.contains('is-page')).toBe(true);
    sheet.querySelector('.hd-win__section').click();
    expect(root.querySelector('.hd-win__sheet')).not.toBeNull();
    root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under)').click();
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__sheet')).not.toBeNull();
    root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__close').click();
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__sheet')).toBeNull();
    root._destroy();
  });
});

describe('the attention card', () => {
  async function mount() {
    const { default: widget } = await import('./window.js');
    const alertsMod = await import('../core/alerts.js');
    alertsMod.resetAlerts();
    const dismissed = [];
    const ctx = {
      states: { 'lock.front_door_lock': { state: 'locked', attributes: {} } },
      config: { tiles: [], locks: { entities: ['lock.front_door_lock'] } },
      api: { dismissHouseAlert: async (key) => { dismissed.push(key); } },
      frigate: { snapshotUrl: (c) => `/snap/${c}` },
      callService: () => {},
    };
    const root = widget.render(ctx);
    document.body.append(root);
    return { root, dismissed, alertsMod };
  }

  it('turns the lock pill amber for a warning and raises the card for a critical one, once', async () => {
    const { root, dismissed, alertsMod } = await mount();
    expect(root.querySelector('.hd-win__pill').textContent).toBe('All secure');

    alertsMod.setAlerts([{ rule_id: 'house:washer', key: 'washer', name: 'Washer is done', text: 'Washer is done', severity: 'info', seconds: 900 }]);
    expect(root.querySelector('.hd-win__pill.is-attention').textContent).toBe('Washer is done');
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__attn')).toBeNull();

    const door = { rule_id: 'house:door', key: 'door', name: 'Someone is at the front door', text: 'Someone is at the front door', severity: 'critical', camera: 'frontdoor', seconds: 0 };
    alertsMod.setAlerts([door, { rule_id: 'house:washer', key: 'washer', name: 'Washer is done', text: 'Washer is done', severity: 'info', seconds: 900 }]);
    const card = root.querySelector('.hd-win__attn');
    // The snapshot at once, the live picture layered over it (2026-10-29: a
    // snapshot a second alone moved whoever was at the door in jumps).
    const cam = card.querySelector('.hd-win__attn-cam');
    expect(cam.querySelector('.hd-win__camera-poster').getAttribute('src')).toBe('/snap/frontdoor');
    expect(cam.querySelector('.hd-win__camera-layer').dataset.camera).toBe('frontdoor');
    expect([...card.querySelectorAll('.hd-win__attn-what b')].map((b) => b.textContent))
      .toEqual(['Someone is at the front door', 'Washer is done']);
    expect(card.querySelectorAll('.hd-win__attn-what span')[1].textContent).toBe('for 15 min');

    // Dismiss clears a house alert everywhere, and the card moves on to the next.
    card.querySelector('.hd-win__chip.is-solid').click();
    expect(dismissed).toEqual(['door']);
    expect([...root.querySelectorAll('.hd-win__attn-what b')].map((b) => b.textContent)).toEqual(['Washer is done']);
    root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under)').click();
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__attn')).toBeNull();
    root._destroy();
  });

  it('rings a timer that went off with a big Stop, which stops it everywhere', async () => {
    const { root, dismissed, alertsMod } = await mount();
    alertsMod.setAlerts([{ rule_id: 'house:ha-timer-kitchen_timer', key: 'ha-timer-kitchen_timer', name: 'Kitchen Timer is done', text: 'Kitchen Timer is done', kind: 'timer', severity: 'warn', seconds: 0 }]);
    const card = root.querySelector('.hd-win__attn');
    expect(card).not.toBeNull();
    const stop = card.querySelector('.hd-win__attn-stop');
    expect(stop.textContent).toBe('Stop');
    stop.click();
    expect(dismissed).toEqual(['ha-timer-kitchen_timer']);
    root._destroy();
  });

  it('offers Home Assistant\'s action button before Dismiss: confirmed, run on the server, gone on success', async () => {
    const { default: widget } = await import('./window.js');
    const alertsMod = await import('../core/alerts.js');
    alertsMod.resetAlerts();
    const ran = [];
    let answer = () => Promise.resolve({ ok: true, already: false });
    const ctx = {
      states: {},
      config: { tiles: [] },
      api: { runHouseAlertAction: (key) => { ran.push(key); return answer(); }, dismissHouseAlert: async () => {} },
      callService: () => {},
    };
    const root = widget.render(ctx);
    document.body.append(root);
    const car = { rule_id: 'house:car', key: 'car', name: 'Cold morning', text: 'Cold morning', severity: 'critical',
      seconds: 0, action: { label: 'Warm up the car', script: 'script.warm_up_car', confirm: true } };
    alertsMod.setAlerts([car]);
    const card = root.querySelector('.hd-win__attn');
    const chips = [...card.querySelectorAll('.hd-win__chip')];
    const action = card.querySelector('.hd-win__attn-action');
    expect(action.textContent).toBe('Warm up the car');
    expect(action.classList.contains('is-solid')).toBe(true);
    expect(chips.indexOf(action)).toBeLessThan(chips.findIndex((c) => c.textContent === 'Dismiss'));

    // A failure is said on the chip, and the card stays.
    answer = () => Promise.reject(new Error('Home Assistant did not run Warm up the car'));
    action.click();
    expect(action.textContent).toBe('Tap again to warm up the car');
    expect(ran).toEqual([]);
    action.click();
    expect(ran).toEqual(['car']);
    await new Promise((r) => setTimeout(r, 0));
    expect(action.textContent).toBe('Home Assistant did not run Warm up the car');
    expect(action.classList.contains('is-error')).toBe(true);
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__attn')).not.toBeNull();

    // Then it works: the card goes.
    answer = () => Promise.resolve({ ok: true, already: false });
    action.click();
    action.click();
    expect(ran).toEqual(['car', 'car']);
    await new Promise((r) => setTimeout(r, 0));
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__attn')).toBeNull();
    root._destroy();
  });

  it('runs an action Home Assistant said needs no confirmation on the first tap', async () => {
    const { default: widget } = await import('./window.js');
    const alertsMod = await import('../core/alerts.js');
    alertsMod.resetAlerts();
    const ran = [];
    const ctx = { states: {}, config: { tiles: [] }, callService: () => {},
      api: { runHouseAlertAction: async (key) => { ran.push(key); return { ok: true }; } } };
    const root = widget.render(ctx);
    document.body.append(root);
    alertsMod.setAlerts([{ rule_id: 'house:fan', key: 'fan', name: 'Humid', text: 'Humid', severity: 'critical',
      seconds: 0, action: { label: 'Run the fan', script: 'script.fan', confirm: false } }]);
    root.querySelector('.hd-win__attn-action').click();
    expect(ran).toEqual(['fan']);
    // A rule alert (not Home Assistant's) never gets one.
    alertsMod.setAlerts([{ rule_id: 'doors', entity_id: 'binary_sensor.back', key: 'x', name: 'Back door', text: 'Back door',
      severity: 'critical', seconds: 0, action: { label: 'Nope', script: 'script.nope' } }]);
    expect(root.querySelector('.hd-win__attn-action')).toBeNull();
    root._destroy();
  });

  it('takes Home Assistant\'s camera popups on the glass and gives the claim back when it goes', async () => {
    const { root } = await mount();
    const { offerAttention } = await import('../core/attention.js');
    expect(offerAttention({ type: 'popup_widget', widget: { type: 'clock' } })).toBe(false);
    expect(offerAttention({ type: 'popup_widget', label: 'Front porch', duration: 60,
      widget: { type: 'camera', config: { camera: 'front_porch' } } })).toBe(true);
    expect(root.querySelector('.hd-win__attn-what b').textContent).toBe('Front porch');
    expect(root.querySelector('.hd-win__pill').textContent).toBe('All secure', 'a popup is not an alert');
    offerAttention({ type: 'dismiss_overlay' });
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__attn')).toBeNull();
    root._destroy();
    expect(offerAttention({ type: 'popup_widget', widget: { type: 'camera', config: { camera: 'x' } } })).toBe(false);
  });
});

describe('a camera popup at night', () => {
  it('is not shown on a night face unless it is urgent', async () => {
    const { default: widget } = await import('./window.js');
    const { previewNight } = await import('./window-day.js');
    previewNight(60);
    const root = widget.render({ states: {}, config: { tiles: [] }, api: {}, frigate: { snapshotUrl: (c) => `/snap/${c}` }, callService: () => {} });
    document.body.append(root);
    const { offerAttention } = await import('../core/attention.js');
    const pop = { type: 'popup_widget', label: 'Front porch', duration: 60, widget: { type: 'camera', config: { camera: 'front_porch' } } };
    expect(offerAttention(pop)).toBe(true);
    expect(root.querySelector('.hd-win__attn')).toBeNull();
    offerAttention({ ...pop, urgent: true });
    expect(root.querySelector('.hd-win__attn')).not.toBeNull();
    previewNight(0);
    root._destroy();
  });
});

describe('the tablet off its dock', () => {
  it('swaps the room tiles for the house remote tiles while unplugged', async () => {
    const { default: widget } = await import('./window.js');
    const plugged = (state) => ({ 'binary_sensor.tab_plugged_in': { state, attributes: {} } });
    const ctx = {
      states: plugged('on'),
      config: {
        tiles: [{ kind: 'page', label: 'Room', page: 'x' }],
        handheld: { entity: 'binary_sensor.tab_plugged_in', tiles: [{ kind: 'page', label: 'House', page: 'y' }, { kind: 'page', label: 'Cameras', page: 'z' }] },
      },
      api: {},
    };
    const root = widget.render(ctx);
    const labels = () => [...root.querySelectorAll('.hd-win__tile-label span')].map((n) => n.textContent);
    expect(labels()).toEqual(['Room']);
    widget.update(root, { ...ctx, states: plugged('off') });
    expect(labels()).toEqual(['House', 'Cameras']);
    expect(root.querySelector('.hd-win').classList.contains('is-handheld')).toBe(true);
    root._destroy();
  });
});

describe('the tablet app says when it leaves the dock', () => {
  it('follows the app over the entity, at once, and stops listening when destroyed', async () => {
    const { default: widget } = await import('./window.js');
    const ctx = {
      // Home Assistant still says docked: the app's own word wins.
      states: { 'binary_sensor.tab_plugged_in': { state: 'on', attributes: {} } },
      config: {
        tiles: [{ kind: 'page', label: 'Room', page: 'x' }],
        handheld: { entity: 'binary_sensor.tab_plugged_in', tiles: [{ kind: 'page', label: 'House', page: 'y' }] },
      },
      api: {},
    };
    globalThis.__hfPlugged = true;
    try {
      const root = widget.render(ctx);
      const labels = () => [...root.querySelectorAll('.hd-win__tile-label span')].map((n) => n.textContent);
      expect(labels()).toEqual(['Room']);
      globalThis.__hfPlugged = false;
      window.dispatchEvent(new CustomEvent('homeframe-power', { detail: { plugged: false } }));
      expect(labels()).toEqual(['House']);
      globalThis.__hfPlugged = true;
      window.dispatchEvent(new CustomEvent('homeframe-power', { detail: { plugged: true } }));
      expect(labels()).toEqual(['Room']);
      root._destroy();
      globalThis.__hfPlugged = false;
      window.dispatchEvent(new CustomEvent('homeframe-power', { detail: { plugged: false } }));
      expect(labels()).toEqual(['Room']);
    } finally {
      delete globalThis.__hfPlugged;
    }
  });
});

describe('a finger on the glass', () => {
  it('never loses its target to a state batch: tiles, the pill and the room chips stay put', async () => {
    const { default: widget } = await import('./window.js');
    const base = {
      'light.k': { state: 'on', attributes: { brightness: 80 } },
      'lock.front': { state: 'locked', attributes: {} },
      'media_player.kitchen': { state: 'playing', attributes: { media_title: 'A', media_position: 1, media_duration: 300 } },
    };
    const ctx = {
      states: base,
      config: {
        tiles: [{ kind: 'light', label: 'Lights', entities: ['light.k'] }, { kind: 'media', label: 'Speaker', entity: 'media_player.kitchen' }],
        locks: { entities: ['lock.front'] },
        speakers: { entities: ['media_player.kitchen'] },
      },
      api: {},
      callService: () => {},
    };
    const root = widget.render(ctx);
    document.body.append(root);
    const tile = root.querySelector('.hd-win__tile');
    const pill = root.querySelector('.hd-win__pill');
    root.querySelectorAll('.hd-win__tile')[1].click(); // the music sheet
    const chip = root.querySelector('.hd-win__room');
    let removed = 0;
    const watch = new MutationObserver((records) => { for (const r of records) removed += r.removedNodes.length; });
    watch.observe(root, { childList: true, subtree: true });
    // The track's position ticks every second: nothing a finger could be on may move.
    for (let s = 2; s < 8; s += 1) {
      const states = { ...base, 'media_player.kitchen': { ...base['media_player.kitchen'], attributes: { ...base['media_player.kitchen'].attributes, media_position: s } } };
      widget.update(root, { ...ctx, states });
    }
    await Promise.resolve();
    watch.disconnect();
    expect(tile.isConnected && pill.isConnected && chip.isConnected).toBe(true);
    expect(removed).toBe(0);
    root._destroy();
  });
});

describe('asking and telling, in the window', () => {
  it('a fix in the attention card asks by a second tap, and a room message shows as a note', async () => {
    vi.useFakeTimers();
    const { default: widget } = await import('./window.js');
    const alertsMod = await import('../core/alerts.js');
    const { offerAttention } = await import('../core/attention.js');
    alertsMod.resetAlerts();
    const calls = [];
    const ctx = { states: {}, config: { tiles: [] }, api: {}, callService: (d, s, o) => calls.push([d, s, o.target.entity_id]) };
    const root = widget.render(ctx);
    document.body.append(root);
    alertsMod.setAlerts([{ rule_id: 'garage_open', entity_id: 'cover.garage', name: 'Garage', text: 'Garage is open', severity: 'critical', seconds: 700 }]);
    const fix = [...root.querySelectorAll('.hd-win__chip')].find((c) => c.textContent === 'Close it');
    fix.click();
    expect(calls).toEqual([]);
    expect(fix.textContent).toBe('Tap again to close');
    fix.click();
    expect(calls).toEqual([['cover', 'close_cover', 'cover.garage']]);
    expect(document.querySelector('.hd-dialog, .hd-confirm, [role=alertdialog]:not(.hd-win__attn)')).toBeNull();

    expect(offerAttention({ type: 'toast', message: 'Dinner is ready', tone: 'info' })).toBe(true);
    expect(root.querySelector('.hd-win__note').textContent).toBe('Dinner is ready');
    vi.advanceTimersByTime(20000);
    expect(root.querySelector('.hd-win__note')).toBeNull();

    // An announcement says how long it stays: the attention card, for that long.
    expect(offerAttention({ type: 'toast', title: 'Kitchen', message: 'Dinner is ready', seconds: 45, tone: 'info' })).toBe(true);
    const card = root.querySelector('.hd-win__attn');
    expect(card.textContent).toContain('Dinner is ready');
    vi.advanceTimersByTime(44000);
    expect(root.querySelector('.hd-win__attn')).not.toBeNull();
    vi.advanceTimersByTime(2000);
    expect(root.querySelector('.hd-win__attn[aria-label="Kitchen"]')).toBeNull();
    root._destroy();
    vi.useRealTimers();
  });
});

describe('family notes on the glance', () => {
  it('are quiet lines, gone when the note expires', async () => {
    const { setNotes } = await import('../core/notes.js');
    const { default: widget } = await import('./window.js');
    const root = widget.render({ states: {}, config: { tiles: [] }, api: {} });
    document.body.append(root);
    setNotes([{ id: 'a', text: 'Pick up milk', expires: null }]);
    expect(root.querySelector('.hd-win__lines').textContent).toContain('Pick up milk');
    setNotes([]);
    expect(root.querySelector('.hd-win__lines').textContent).not.toContain('Pick up milk');
    root._destroy();
  });
});

describe('the morning brief', () => {
  it('is on in the morning window while nobody sleeps', async () => {
    const { isMorningFor } = await import('./window.js');
    const seven = new Date('2026-10-28T07:00:00');
    const night = { night: { entity: 'input_select.house_sleep', states: ['asleep'] } };
    expect(isMorningFor(night, { 'input_select.house_sleep': { state: 'awake' } }, seven)).toBe(true);
    expect(isMorningFor(night, { 'input_select.house_sleep': { state: 'asleep' } }, seven)).toBe(false);
    // No night entity on the board: the morning window alone, whatever the house calls its sleep.
    expect(isMorningFor({}, { 'input_select.sleep_state': { state: 'asleep' } }, seven)).toBe(true);
    expect(isMorningFor({}, {}, new Date('2026-10-28T12:00:00'))).toBe(false);
    expect(isMorningFor({ morning: false }, {}, seven)).toBe(false);
  });

  it('says the day: the rain window, high and low; today’s events; who leaves when', async () => {
    const { dayWeatherLine, todayLines, leaveByLine } = await import('./window.js');
    const now = new Date('2026-10-28T07:00:00');
    const hourly = [7, 8, 9, 10, 11, 12].map((h) => ({ datetime: `2026-10-28T${String(h).padStart(2, '0')}:00:00`, condition: h < 11 ? 'rainy' : 'cloudy' }));
    const daily = [{ datetime: '2026-10-28T12:00:00', condition: 'rainy', temperature: 57.6, templow: 46.8 }];
    expect(dayWeatherLine(daily, hourly, now)).toBe('Rain until 11 AM, then clearing · high 58°, low 47°');
    const events = [
      { summary: 'Sam working', start: { dateTime: '2026-10-28T08:00:00' }, end: { dateTime: '2026-10-28T17:00:00' } },
      { summary: 'Vet', start: { dateTime: '2026-10-28T15:30:00' }, end: { dateTime: '2026-10-28T16:00:00' } },
      { summary: 'Tomorrow thing', start: { dateTime: '2026-10-29T08:00:00' }, end: { dateTime: '2026-10-29T09:00:00' } },
    ];
    expect(todayLines(events, now)).toEqual(['8 AM · Sam working', '3:30 PM · Vet']);
    // The vet on both grown-ups' calendars, one of them in UTC: said once (#81).
    const shared = [...events, { ...events[1], summary: 'Vet ', start: { dateTime: new Date('2026-10-28T15:30:00').toISOString() } }];
    expect(todayLines(shared, now)).toEqual(['8 AM · Sam working', '3:30 PM · Vet']);
    const sensor = { state: '7:29 AM', attributes: { friendly_name: 'Sam Leave By' } };
    expect(leaveByLine('sensor.sam_leave_by', sensor, new Date('2026-10-28T06:30:00')))
      .toBe('Sam leaves by 7:29 AM');
    expect(leaveByLine('sensor.sam_leave_by', sensor, new Date('2026-10-28T07:40:00')), 'a late start')
      .toBe('Sam was due to leave at 7:29 AM');
    const home = (state) => ({ 'person.sam': { state } });
    expect(leaveByLine('sensor.sam_leave_by', sensor, new Date('2026-10-28T07:00:00'), home('home'))).toBe('Sam leaves by 7:29 AM');
    expect(leaveByLine('sensor.sam_leave_by', sensor, new Date('2026-10-28T07:31:00'), home('not_home')), 'out of the door').toBe('');
    expect(leaveByLine('sensor.sam_leave_by', sensor, new Date('2026-10-28T09:33:00')), 'long gone').toBe('');
    expect(leaveByLine('sensor.x_leave_by', { state: '17:05' }, new Date('2026-10-28T16:00:00'))).toBe('X leaves by 17:05');
    expect(leaveByLine('sensor.x_leave_by', { state: 'unknown' })).toBe('');
  });

  it('drops a brief’s leave-by once the person has gone, and says when it is late', async () => {
    const { briefLeaveLine } = await import('./window-day.js');
    const at = new Date('2026-11-03T07:23:00');
    const leave = { name: 'Sam', at_ms: at.getTime() };
    const states = (state) => ({ 'person.sam': { state } });
    expect(briefLeaveLine(leave, new Date('2026-11-03T07:00:00'), states('home'))).toMatch(/^Sam leaves by 7:23/);
    expect(briefLeaveLine(leave, new Date('2026-11-03T07:29:00'), states('home'))).toMatch(/^Sam was due to leave at 7:23/);
    expect(briefLeaveLine(leave, new Date('2026-11-03T07:29:00'), states('not_home'))).toBe('');
  });
});

describe('the classic now-playing bar stays hidden across a republish', () => {
  it('a new window mounting before the old one tears down keeps the page marked', async () => {
    const { default: widget } = await import('./window.js');
    const ctx = { states: {}, config: { tiles: [] }, api: {} };
    const old = widget.render(ctx);
    const next = widget.render(ctx);
    old._destroy();
    expect(document.documentElement.classList.contains('hd-has-window')).toBe(true);
    next._destroy();
    expect(document.documentElement.classList.contains('hd-has-window')).toBe(false);
  });
});

describe('at rest and at night', () => {
  async function mount(config, states = {}) {
    const { default: widget } = await import('./window.js');
    const root = widget.render({ states, config: { tiles: [], ...config }, callService: () => {} });
    document.body.append(root);
    return { instance: root._face, root };
  }

  it('rests as itself, over its photo as the board or the panel asks, and leaves rest to the saver for "clock"', async () => {
    const { restFace, restsOnPhoto } = await import('../core/rest.js');
    const auto = await mount({});
    expect(restFace()).toBe('window');
    // Left to the panel: the tablet's "photos" rests on the photos, a wall's ambient on black.
    expect(restsOnPhoto('photos')).toBe(true);
    expect(restsOnPhoto('ambient')).toBe(false);
    auto.instance.destroy();
    expect(restFace()).toBeNull();
    const photo = await mount({ rest: 'photo' });
    expect(restsOnPhoto('ambient')).toBe(true);
    photo.instance.destroy();
    const dark = await mount({ rest: 'dark' });
    expect(restsOnPhoto('photos')).toBe(false);
    dark.instance.destroy();
    const clock = await mount({ rest: 'clock' });
    expect(restFace()).toBeNull();
    clock.instance.destroy();
  });

  it('wakes as one cross-fade to a board already on the GPU: nothing it fades in is undrawn at rest', () => {
    // At opacity 0 cc drops a layer's tiles and decoded pictures, and the kitchen's
    // wake waited 52-91 ms on the photo's decode with the fade half drawn (2026-11-26).
    const css = resolveWindowTokens(readRuntimeCss());
    const rule = (selector) => {
      const at = css.indexOf(`${selector} {`);
      return at === -1 ? '' : css.slice(at, css.indexOf('}', at));
    };
    expect(rule(":root.hd-rest-window:not([data-tier='low']):not(.hd-rest-photo) .hd-backdrop")).toContain('opacity: .001');
    expect(css).toMatch(/:root\.hd-rest-window:not\(\[data-tier='low'\]\) \.hd-win__tiles,\s*:root\.hd-rest-window:not\(\[data-tier='low'\]\) \.hd-win__quiet \{ opacity: \.001; \}/);
    // Its own layer, so the fade composites it rather than re-rastering it.
    expect(rule(":root.hd-has-window:not([data-tier='low']) .hd-backdrop")).toContain('will-change: opacity');
    // The ground under the photo is the rest's black awake too: no purple first frame.
    expect(rule(":root.hd-has-window:not(.hd-wall-boot) .hd-canvas[data-background='album']")).toContain('background: #000');
    // Parked sheets still are not drawn at rest (window-park.js primes them awake).
    expect(css).toMatch(/:root\.hd-rest-window \.hd-win__overlay\.is-parked \{ opacity: 0; \}/);
  });

  it('goes dark all the way down at night, photo included, and gives the page back after', async () => {
    const night = { entity: 'input_select.sleep_state', states: ['asleep'] };
    const { instance } = await mount({ night }, { 'input_select.sleep_state': { state: 'asleep', attributes: {} } });
    expect(document.documentElement.classList.contains('hd-win-night')).toBe(true);
    instance.update({ 'input_select.sleep_state': { state: 'awake', attributes: {} } });
    // Awake by the sleep state, but the clock window can still say night: pin the time.
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-10-28T12:00:00'));
    instance.update({ 'input_select.sleep_state': { state: 'awake', attributes: {} } });
    // Day comes once nothing on this window moves (window.js setNight): an
    // alert card a test before left in the house rises as it mounts.
    await new Promise((resolve) => { setTimeout(resolve, 600); });
    expect(document.documentElement.classList.contains('hd-win-night')).toBe(false);
    vi.useRealTimers();
    instance.update({ 'input_select.sleep_state': { state: 'asleep', attributes: {} } });
    instance.destroy();
    expect(document.documentElement.classList.contains('hd-win-night')).toBe(false);
  });
});

describe('a speaker tile through a quiet moment', () => {
  it('keeps saying the music plays through a few seconds of idle, and stops saying it after', async () => {
    vi.useFakeTimers();
    try {
      const { default: widget } = await import('./window.js');
      const playing = { state: 'playing', attributes: { friendly_name: 'Living room', media_title: 'Song' } };
      const states = { 'media_player.kitchen': { state: 'idle', attributes: {} }, 'media_player.living_room': playing };
      const config = {
        tiles: [{ kind: 'media', label: 'Kitchen speaker', entity: 'media_player.kitchen' }],
        speakers: { entities: ['media_player.kitchen', 'media_player.living_room'] },
      };
      const ctx = { states, config, callService: () => {} };
      const root = widget.render(ctx);
      const push = (next) => widget.update(root, { ...ctx, states: next });
      document.body.append(root);
      const value = () => root.querySelector('.hd-win__tile-value').textContent;
      expect(value()).toContain('playing');
      const quiet = { ...states, 'media_player.living_room': { ...playing, state: 'idle' } };
      push(quiet);
      expect(value()).toContain('playing');
      push(states);
      vi.advanceTimersByTime(20_000);
      push(quiet);
      vi.advanceTimersByTime(13_000);
      expect(value()).toBe('Ready');
      root._face.destroy();
      root.remove();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('what is playing here', () => {
  it('leads the lines, and the Now Playing card says it for as long as it plays (#128)', async () => {
    const { default: widget } = await import('./window.js');
    (await import('../core/alerts.js')).resetAlerts(); // an earlier test's card would cover it
    // The card is a part loaded on demand (core/lazy.js): in, as after a board's first moments.
    (await (await import('./window-playing.js')).nowPlayingPart.load())._settleCardStyles();
    const song = (title) => ({ state: 'playing', attributes: { friendly_name: 'Kitchen', media_title: title, media_artist: 'Trio', app_id: 'music_assistant' } });
    const base = { 'media_player.kitchen': song('First') };
    const ctx = {
      states: base,
      config: { tiles: [{ kind: 'media', label: 'Speaker', entity: 'media_player.kitchen' }], speakers: { entities: ['media_player.kitchen'] } },
      callService: () => {},
    };
    const root = widget.render(ctx);
    document.body.append(root);
    expect(root.querySelector('.hd-win__line').textContent).toBe('First · Trio');
    // The part and its stylesheet are in: the card mounts in the same turn of the loop.
    await new Promise((resolve) => setTimeout(resolve));
    // The card says what plays from the first paint; the few-second chip is
    // not drawn over it, on the first paint or on a new track.
    const card = root.querySelector('.hd-win__now');
    expect(card.hidden).toBe(false);
    expect(card.querySelector('.hd-win__now-title').textContent).toBe('First');
    expect(root.querySelector('.hd-win__track')).toBeNull();
    widget.update(root, { ...ctx, states: { 'media_player.kitchen': song('Second') } });
    expect(root.querySelector('.hd-win__track')).toBeNull();
    expect(card.querySelector('.hd-win__now-title').textContent).toBe('Second');
    expect(card.querySelector('.hd-win__now-sub').textContent).toContain('Trio');
    expect(card.querySelector('.hd-win__now-sub').textContent).toContain('Kitchen');
    card.querySelector('.hd-win__now-open').click();
    expect(root.querySelector('.hd-win__sheet.is-media, .hd-win__overlay')).not.toBeNull();
    // The TV's sound is not a song.
    widget.update(root, { ...ctx, states: { 'media_player.kitchen': { state: 'playing', attributes: { media_title: 'TV Audio', app_id: 'com.sonos.tv' } } } });
    expect([...root.querySelectorAll('.hd-win__line')].map((l) => l.textContent)).not.toContain('TV Audio');
    expect(card.hidden).toBe(true);
    root._destroy();
    root.remove();
  });
});

describe('a big screen', () => {
  it('has the next hours and the next two things; the strip skips past hours and says rain only when likely', async () => {
    const { hourStrip, nextEventLines } = await import('./window.js');
    const now = new Date('2026-10-28T09:40:00');
    const hourly = [8, 10, 11, 12].map((h, i) => ({ datetime: `2026-10-28T${String(h).padStart(2, '0')}:00:00`, temperature: 45 + i, precipitation_probability: i * 20 }));
    const strip = hourStrip(hourly, now);
    expect(strip.map((h) => h.temp)).toEqual(['46°', '47°', '48°']);
    expect(strip.map((h) => h.wet)).toEqual(['', '40%', '60%']);
    const events = [
      { summary: 'Vet', start: { dateTime: '2026-10-28T15:30:00' }, end: { dateTime: '2026-10-28T16:00:00' } },
      { summary: 'Dinner', start: { dateTime: '2026-10-28T19:00:00' }, end: { dateTime: '2026-10-28T20:00:00' } },
      { summary: 'Next week', start: { dateTime: '2026-11-04T19:00:00' }, end: { dateTime: '2026-11-04T20:00:00' } },
    ];
    expect(nextEventLines(events, now, 2)).toEqual(['Vet at 3:30 PM', 'Dinner at 7 PM']);
    expect(nextEventLines(events, now, 5)).toHaveLength(2);
  });
});

describe('mounted into a running page', () => {
  it('renders when alerts and people are already loaded and call back at once (a live publish)', async () => {
    // onAlerts and onPeopleLoaded answer synchronously on a page that has run a
    // while; a painter reaching a later declaration threw and every wall's
    // window failed on a live publish (2026-10-28). Fresh boots never saw it.
    const { default: widget } = await import('./window.js');
    const alertsMod = await import('../core/alerts.js');
    const people = await import('../core/people.js');
    alertsMod.resetAlerts();
    alertsMod.setAlerts([]);
    await people.loadPeople(async () => ({ ok: true, json: async () => ({ people: [] }) }));
    const ctx = {
      states: { 'person.alex': { state: 'home', attributes: { friendly_name: 'Alex', entity_picture: '/api/image/alex.png' } }, 'lock.front': { state: 'locked', attributes: {} } },
      config: { tiles: [{ kind: 'light', label: 'Lights', entities: ['light.k'] }], locks: { entities: ['lock.front'] }, people: { entities: ['person.alex'] } },
      callService: () => {},
      api: {},
    };
    const root = widget.render(ctx);
    expect(root.querySelector('.hd-win')).not.toBeNull();
    expect(root.querySelector('.hd-win__pill').textContent).toBe('All secure');
    root._destroy();
    alertsMod.resetAlerts();
    people._resetPeople();
  });
});

describe('a sheet is painted before it is put on the glass (crawl FRAME, 2026-11-28)', () => {
  it('a light page arrives with its level, not sliding up from the minimum', async () => {
    const { default: widget } = await import('./window.js');
    const states = {
      'light.kitchen_bar': { state: 'on', attributes: { brightness: 160, friendly_name: 'Kitchen Bar lights', supported_color_modes: ['brightness'] } },
      'light.kitchen_pendant': { state: 'off', attributes: { friendly_name: 'Kitchen Pendant' } },
    };
    const ctx = {
      states,
      config: { tiles: [{ kind: 'light', label: 'Kitchen lights', entities: ['light.kitchen_bar', 'light.kitchen_pendant'] }] },
      callService: () => {},
      api: {},
    };
    const root = widget.render(ctx);
    document.body.append(root);
    // What each overlay's levels were the moment it was put in the document.
    const atInsert = [];
    const seen = (node) => {
      if (node?.classList?.contains('hd-win__overlay')) {
        atInsert.push([...node.querySelectorAll('.hd-slider__fill')].map((f) => f.style.width));
      }
    };
    const spies = ['appendChild', 'insertBefore'].map((m) => {
      const real = Node.prototype[m];
      return vi.spyOn(Node.prototype, m).mockImplementation(function (node, ...rest) { seen(node); return real.call(this, node, ...rest); });
    });
    const realAppend = Element.prototype.append;
    spies.push(vi.spyOn(Element.prototype, 'append').mockImplementation(function (...nodes) { nodes.forEach(seen); return realAppend.apply(this, nodes); }));
    try {
      root.querySelector('.hd-win__tile--light').click();
      const row = [...root.querySelectorAll('.hd-win__overlay:not(.is-under) .hd-win__row-open')]
        .find((r) => r.textContent.includes('Bar'));
      row.click();
    } finally {
      spies.forEach((s) => s.mockRestore());
    }
    // The room sheet, then the light's page: neither went in at the minimum.
    expect(atInsert.length).toBeGreaterThanOrEqual(2);
    const page = atInsert.at(-1);
    expect(Math.round(parseFloat(page[0]))).toBe(63);
    for (const fills of atInsert) expect(fills.filter((w) => w === '' || w === '0%')).toEqual([]);
    root._destroy();
  });
});

describe('the media stage is a tablet face, never a phone (crawl FIT, 2026-11-28)', () => {
  it('the room TV in an app puts a tablet on its stage, never a phone', async () => {
    const { default: widget } = await import('./window.js');
    const tv = { online: true, asleep: false, home: false, screensaver: false, foreground: 'com.example.video', app: 'A video app' };
    const mount = async (face) => {
      const ctx = {
        states: {},
        config: { ...(face ? { face } : {}), media: { entity: 'media_player.living', tv_room: 'living_room' } },
        callService: () => {},
        api: { roomTv: async () => tv },
      };
      const root = widget.render(ctx);
      document.body.append(root);
      // The remote's first poll answers on the next turns.
      for (let i = 0; i < 5; i += 1) await new Promise((r) => setTimeout(r, 0));
      return root;
    };
    const tablet = await mount(null);
    expect(document.querySelector('.hd-win__stage')).not.toBeNull();
    tablet._destroy();
    document.body.replaceChildren();
    const phone = await mount('phone');
    expect(document.querySelector('.hd-win__stage')).toBeNull();
    phone._destroy();
  });
});
