/**
 * The generic entity detail screen — what replaced the more-info modal.
 *
 * The modal it retires was the v1 terminus for ~20 domains: a centered 560px
 * dialog whose subtitle was the raw `entity_id` and whose body led with a
 * two-column dump of every attribute. What is pinned here is the difference:
 * it is a screen on the shared depth surface (so it stacks and backs out one
 * level), it wears the domain's hue, it says a state rather than an id, its
 * body is the domain's own controls, and the attribute table is folded shut
 * behind "Details" — present for a diagnosis, never a face.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { openEntityDetail } from './entity.js';
import { closeAllDetails, isDetailOpen, openDetail, updateOpenDetails } from './screen.js';
import { el } from '../core/dom.js';

function ctx(overrides = {}) {
  return {
    states: {
      'lock.front': {
        entity_id: 'lock.front',
        state: 'unlocked',
        attributes: { friendly_name: 'Front Door', code_format: null, changed_by: 'keypad' },
      },
      'cover.blinds': {
        entity_id: 'cover.blinds',
        state: 'open',
        attributes: { friendly_name: 'Kitchen Blinds', current_position: 80 },
      },
      'climate.hall': {
        entity_id: 'climate.hall',
        state: 'heat',
        attributes: {
          friendly_name: 'Hallway',
          temperature: 70,
          current_temperature: 68,
          hvac_modes: ['off', 'heat', 'cool'],
        },
      },
      'sensor.humidity': {
        entity_id: 'sensor.humidity',
        state: '44',
        attributes: { friendly_name: 'Humidity', unit_of_measurement: '%' },
      },
    },
    api: {
      getHistory: vi.fn().mockResolvedValue({ history: [] }),
      getLogbook: vi.fn().mockResolvedValue({ entries: [] }),
    },
    callService: vi.fn().mockResolvedValue({}),
    notify: vi.fn(),
    ...overrides,
  };
}

const screen = () => document.querySelector('.hd-detail');
const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  document.body.replaceChildren();
  Element.prototype.setPointerCapture = vi.fn();
});

afterEach(() => {
  closeAllDetails();
  vi.restoreAllMocks();
});

// --- it is a screen, not a modal -------------------------------------------

describe('the surface', () => {
  it('opens on the detail surface, not as a centered dialog', () => {
    openEntityDetail('lock.front', ctx());
    expect(screen()).not.toBeNull();
    // The v1 modal's own markers are gone from the runtime entirely.
    expect(document.querySelector('.hd-moreinfo')).toBeNull();
    expect(document.querySelector('.hd-overlay')).toBeNull();
  });

  it('wears the domain hue the tile that opened it wears', () => {
    // runtime.css has carried detail-screen hues for climate, camera, sensor
    // and the rest since long before anything could construct one.
    openEntityDetail('climate.hall', ctx());
    expect(screen().dataset.domain).toBe('climate');
    closeAllDetails();
    openEntityDetail('cover.blinds', ctx());
    expect(screen().dataset.domain).toBe('cover');
  });

  it('leads with the friendly name and a state, never an entity id', () => {
    // The modal's subtitle was `lock.front`. Nobody on a wall panel is asking
    // which integration slug the door has.
    openEntityDetail('lock.front', ctx());
    expect(screen().querySelector('h2').textContent).toBe('Front Door');
    const sub = screen().querySelector('.hd-detail__sub').textContent;
    expect(sub).not.toContain('lock.front');
    expect(sub.toLowerCase()).toContain('unlock');
  });

  it('stacks under a drill-in instead of landing on top of one', () => {
    // Holding a non-light member inside the group screen used to pop the
    // modal ON TOP of a full-screen sheet: two depth models at once.
    openDetail({ title: 'Kitchen Blinds', body: el('div') });
    openEntityDetail('cover.blinds', ctx());
    expect(screen().querySelector('.hd-detail__back').textContent)
      .toContain('Kitchen Blinds');
    screen().querySelector('.hd-detail__back').click();
    expect(screen().querySelector('h2').textContent).toBe('Kitchen Blinds');
    expect(isDetailOpen()).toBe(true);
  });

  it('routes a light and a speaker to their own designed screens', () => {
    // Asked for generically, a light still deserves its colour wheel.
    const c = ctx({
      states: {
        'light.desk': {
          entity_id: 'light.desk',
          state: 'on',
          attributes: { friendly_name: 'Desk', supported_color_modes: ['hs'], brightness: 200 },
        },
      },
    });
    openEntityDetail('light.desk', c);
    expect(screen().dataset.domain).toBe('light');
    expect(document.querySelector('.hd-ring')).not.toBeNull();
  });

  it('ignores an empty entity rather than opening an empty screen', () => {
    expect(openEntityDetail('', ctx())).toBeNull();
    expect(isDetailOpen()).toBe(false);
  });
});

// --- the body ---------------------------------------------------------------

describe('the body is the domain’s own controls', () => {
  it('gives a lock its lock and unlock, wired to HA’s own services', () => {
    const c = ctx();
    openEntityDetail('lock.front', c);
    [...screen().querySelectorAll('button')]
      .find((button) => button.getAttribute('aria-label') === 'Lock')
      .click();
    expect(c.callService.mock.calls[0].slice(0, 2)).toEqual(['lock', 'lock']);
  });

  it('gives a cover its open/stop/close and a position', () => {
    openEntityDetail('cover.blinds', ctx());
    const labels = [...screen().querySelectorAll('.hd-controls button')].map((button) =>
      button.getAttribute('aria-label'),
    );
    expect(labels).toEqual(['Open', 'Stop', 'Close']);
    expect(screen().querySelector('[role="slider"]')).not.toBeNull();
  });

  it('offers a climate mode as chips, not a native select', () => {
    // A native select on a wall panel opens an OS popup sized for a mouse,
    // below the touch floor, with no keyboard to escape it.
    const c = ctx();
    openEntityDetail('climate.hall', c);
    expect(screen().querySelector('select')).toBeNull();
    const chips = [...screen().querySelectorAll('.hd-pickchip')];
    expect(chips.map((chip) => chip.dataset.option)).toEqual(['off', 'heat', 'cool']);
    // The mode in force is the pressed one.
    expect(chips[1].getAttribute('aria-pressed')).toBe('true');
    chips[2].click();
    expect(c.callService.mock.calls[0][2].serviceData).toEqual({ hvac_mode: 'cool' });
  });

  it('a domain with no builder of its own still gets on/off', () => {
    const c = ctx({
      states: { 'newthing.a': { entity_id: 'newthing.a', state: 'off', attributes: {} } },
    });
    openEntityDetail('newthing.a', c);
    expect(screen().querySelectorAll('.hd-controls button').length).toBeGreaterThan(0);
  });
});

// --- history, logbook, attributes ------------------------------------------

describe('what it has been doing, and what it says about itself', () => {
  it('keeps history and logbook where the modal had them', async () => {
    const c = ctx();
    openEntityDetail('sensor.humidity', c);
    await flush();
    expect(c.api.getHistory).toHaveBeenCalledWith('sensor.humidity', 24, { points: 96 });
    expect(c.api.getLogbook).toHaveBeenCalledWith('sensor.humidity', 24);
    expect(screen().textContent).toContain('History');
    expect(screen().textContent).toContain('Logbook');
  });

  it('asks for more points over a week than over a day', async () => {
    const c = ctx();
    openEntityDetail('sensor.humidity', c);
    await flush();
    [...screen().querySelectorAll('.hd-entity__rangebtn')]
      .find((button) => button.textContent === '7d')
      .click();
    await flush();
    expect(c.api.getHistory).toHaveBeenLastCalledWith('sensor.humidity', 168, { points: 168 });
  });

  it('says so honestly when history cannot be reached', async () => {
    const c = ctx();
    c.api.getHistory = vi.fn().mockRejectedValue(new Error('down'));
    openEntityDetail('sensor.humidity', c);
    await flush();
    expect(screen().textContent).toContain('History unavailable');
  });

  it('logs a door in its own words — "Closed", not the ambiguous "Off"', async () => {
    // The front-door complaint reaching the log: a bare {state:'off'} formatted
    // to "changed to Off". The entity's device_class travels with the state so
    // the door reads "changed to Closed" — the same Open/Closed the face shows.
    const c = ctx({
      states: {
        'binary_sensor.front_door': {
          entity_id: 'binary_sensor.front_door',
          state: 'off',
          attributes: { friendly_name: 'Front Door', device_class: 'door' },
        },
      },
    });
    c.api.getLogbook = vi.fn().mockResolvedValue({
      entries: [
        { when: 1_700_000_000, name: 'Front Door', state: 'off' },
        { when: 1_700_000_100, name: 'Front Door', state: 'on' },
      ],
    });
    openEntityDetail('binary_sensor.front_door', c);
    await flush();
    const log = screen().querySelector('.hd-logbook').textContent;
    expect(log).toContain('changed to Closed');
    expect(log).toContain('changed to Open');
    expect(log).not.toMatch(/changed to O(n|ff)\b/);
  });

  it('offers no phantom control on a read-only door (the front-door bug)', () => {
    // A contact sensor has no service; the detail's control area must be empty
    // rather than dressing up a homeassistant.turn_on/off pair that does
    // nothing. History/logbook/attributes still render below.
    const c = ctx({
      states: {
        'binary_sensor.front_door': {
          entity_id: 'binary_sensor.front_door',
          state: 'off',
          attributes: { friendly_name: 'Front Door', device_class: 'door' },
        },
      },
    });
    openEntityDetail('binary_sensor.front_door', c);
    expect(screen().querySelectorAll('.hd-controls button')).toHaveLength(0);
    expect(screen().querySelector('.hd-controls--readonly')).not.toBeNull();
  });

  it('demotes the attributes to a fold that starts shut', () => {
    // The modal's face WAS this table. It is a diagnostic, so it keeps its
    // place and loses its prominence.
    openEntityDetail('lock.front', ctx());
    const fold = screen().querySelector('.hd-entity__details');
    expect(fold).not.toBeNull();
    expect(fold.open).toBe(false);
    expect(fold.querySelector('summary').textContent).toBe('Details');
    expect(fold.querySelector('.hd-attrs')).not.toBeNull();
  });

  it('never renders an attribute value as markup (FR-SEC-6)', () => {
    const c = ctx({
      states: {
        'sensor.evil': {
          entity_id: 'sensor.evil',
          state: 'ok',
          attributes: { note: '<img src=x onerror=alert(1)>' },
        },
      },
    });
    openEntityDetail('sensor.evil', c);
    expect(screen().querySelector('img')).toBeNull();
    expect(screen().querySelector('.hd-attrs__value').textContent)
      .toBe('<img src=x onerror=alert(1)>');
  });
});

// --- live ------------------------------------------------------------------

describe('the screen is live', () => {
  it('a lock locked from elsewhere repaints the state line and the controls', () => {
    const c = ctx();
    openEntityDetail('lock.front', c);
    expect(screen().querySelector('.hd-detail__sub').textContent.toLowerCase())
      .toContain('unlock');

    updateOpenDetails(
      {
        'lock.front': {
          entity_id: 'lock.front',
          state: 'locked',
          attributes: { friendly_name: 'Front Door' },
        },
      },
      ['lock.front'],
    );
    expect(screen().querySelector('.hd-detail__sub').textContent.toLowerCase())
      .toContain('lock');
    // And the controls re-mark which state is in force — the same convention
    // the vacuum and alarm builders follow.
    const primary = [...screen().querySelectorAll('.hd-btn--primary')].map((button) =>
      button.getAttribute('aria-label'),
    );
    expect(primary).toEqual(['Lock']);
  });

  it('ignores a batch that says nothing about this entity', () => {
    const c = ctx();
    openEntityDetail('lock.front', c);
    const before = screen().querySelector('.hd-controls');
    updateOpenDetails(c.states, ['light.somewhere.else']);
    // Same node: no needless rebuild of controls a finger may be on.
    expect(screen().querySelector('.hd-controls')).toBe(before);
  });

  it('holds a repaint while a finger is down, and applies it on release', () => {
    // Rebuilding a slider mid-drag tears it out from under the finger.
    const c = ctx();
    openEntityDetail('cover.blinds', c);
    const host = screen().querySelector('.hd-entity__controls');
    const before = host.firstElementChild;

    host.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    updateOpenDetails(
      {
        'cover.blinds': {
          entity_id: 'cover.blinds',
          state: 'open',
          attributes: { friendly_name: 'Kitchen Blinds', current_position: 20 },
        },
      },
      ['cover.blinds'],
    );
    expect(host.firstElementChild).toBe(before);

    host.dispatchEvent(new Event('pointerup', { bubbles: true }));
    expect(host.firstElementChild).not.toBe(before);
  });
});

describe('the screen wears the name the card wears', () => {
  // Found by the desk audit: the weather card is titled "Office" on the board
  // and holding it opened a screen headed "Forecast Home" — two names for one
  // thing, one directly under the other, and the second is the entity id's
  // opinion rather than the board's. The status strip already keeps this
  // contract ("titles the sheet with the same name the chip wears").
  const weather = {
    entity_id: 'weather.forecast_home',
    state: 'sunny',
    attributes: { friendly_name: 'Forecast Home', temperature: 80 },
  };

  it('prefers the card title over the entity name', () => {
    openEntityDetail('weather.forecast_home', {
      states: { 'weather.forecast_home': weather },
      callService: vi.fn(),
      config: { entity_id: 'weather.forecast_home', name: 'Office' },
    });
    expect(document.querySelector('.hd-detail__title h2').textContent).toBe('Office');
  });

  it('falls back to the entity name when nothing opened it with a config', () => {
    // The strip and the alert rows open more-info with no card behind them.
    openEntityDetail('weather.forecast_home', {
      states: { 'weather.forecast_home': weather },
      callService: vi.fn(),
    });
    expect(document.querySelector('.hd-detail__title h2').textContent).toBe('Forecast Home');
  });
});

// --- one frame for every sheet (the sheet-*.png audit) ----------------------

describe('the thing and its context', () => {
  it('rides the shared two-column frame: the thing first, the context after', () => {
    openEntityDetail('cover.blinds', ctx());
    const split = screen().querySelector('.hd-detail__split.hd-entity');
    expect(split).not.toBeNull();
    const [thing, context] = split.children;
    expect(thing.classList.contains('hd-detail__thing')).toBe(true);
    expect(context.classList.contains('hd-detail__context')).toBe(true);
    // The figure and the controls are the thing; history, logbook and details
    // are the context.
    expect(thing.querySelector('.hd-entity__figure')).not.toBeNull();
    expect(thing.querySelector('.hd-controls')).not.toBeNull();
    expect(context.querySelector('.hd-entity__history')).not.toBeNull();
    expect(context.querySelector('.hd-entity__logbook')).not.toBeNull();
    expect(context.querySelector('.hd-entity__details')).not.toBeNull();
  });

  it('reads the state at display size, a blind by its position', () => {
    openEntityDetail('cover.blinds', ctx());
    expect(screen().querySelector('.hd-entity__figure').textContent).toBe('80% open');
    closeAllDetails();
    openEntityDetail('sensor.humidity', ctx());
    expect(screen().querySelector('.hd-entity__figure').textContent).toBe('44 %');
  });

  it('a thermostat draws no second figure — its setpoint is the readout', () => {
    openEntityDetail('climate.hall', ctx());
    expect(screen().querySelector('.hd-entity__figure')).toBeNull();
    expect(screen().querySelector('.hd-climate__target').textContent).toBe('70');
  });

  it('hides the Details fold entirely when there is nothing to list', () => {
    const c = ctx({
      states: { 'switch.bare': { entity_id: 'switch.bare', state: 'on', attributes: {} } },
    });
    openEntityDetail('switch.bare', c);
    expect(screen().querySelector('.hd-entity__details').hidden).toBe(true);
  });

  it('counts what the fold holds, beside the one word a reader hears', () => {
    openEntityDetail('lock.front', ctx());
    const summary = screen().querySelector('.hd-entity__details > summary');
    expect(summary.textContent).toBe('Details');
    // code_format and changed_by; friendly_name is noise and hidden.
    expect(summary.dataset.count).toBe('2');
  });
});

/* Batch 1a, commit 3: the generic route no longer spells the house out. */
describe('the generic sheet\u2019s media route', () => {
  it('drops the television too', () => {
    // This route carried the fourth inline copy of "every media_player the
    // panel is subscribed to". It hands the sheet nothing now, and the sheet
    // derives the board's rooms with the televisions removed.
    const GROUPING = 524288 | 1 | 16 | 32 | 4 | 16384;
    const speaker = (id, name, extra = {}) => [id, {
      entity_id: id, state: 'playing',
      attributes: {
        friendly_name: name, supported_features: GROUPING, volume_level: 0.4, ...extra,
      },
    }];
    const base = ctx();
    base.states = Object.fromEntries([
      speaker('media_player.kitchen', 'Kitchen'),
      speaker('media_player.living_room', 'Living room'),
      speaker('media_player.living_room_tv', 'Living room TV', { device_class: 'tv' }),
    ]);
    base.dashboard = { media_players: ['media_player.kitchen', 'media_player.living_room'] };
    openEntityDetail('media_player.kitchen', base);
    const rows = [...document.querySelectorAll('.hd-room')].map((n) => n.dataset.entity);
    expect(rows).toEqual(['media_player.kitchen', 'media_player.living_room']);
    expect(document.querySelector('.hd-room[data-entity$="_tv"]')).toBeNull();
  });

  it("puts the board's rooms first, so a ctx without the board answers differently", () => {
    /* What the sheet loses when a hand-built ctx omits `dashboard`: step 3
     * of `speakersFor` is the board's scope in the order the board authored
     * it, and without a board the whole house arrives alphabetically
     * instead. Same SET either way, so nothing appears or disappears — but
     * the rows are in a different order, and that is the visible half of
     * "every ctx carries the board" (runtime/index.js:473, :496). */
    const GROUPING = 524288 | 1 | 16 | 32 | 4 | 16384;
    const speaker = (id, name) => [id, {
      entity_id: id, state: 'playing',
      attributes: { friendly_name: name, supported_features: GROUPING, volume_level: 0.4 },
    }];
    const states = Object.fromEntries([
      speaker('media_player.aaa_guest', 'Guest room'),
      speaker('media_player.kitchen', 'Kitchen'),
      speaker('media_player.living_room', 'Living room'),
    ]);
    const board = { media_players: ['media_player.kitchen', 'media_player.living_room'] };
    const rooms = () => [...document.querySelectorAll('.hd-room')].map((n) => n.dataset.entity);

    const withBoard = ctx();
    withBoard.states = states;
    withBoard.dashboard = board;
    openEntityDetail('media_player.kitchen', withBoard);
    expect(rooms()).toEqual([
      'media_player.kitchen', 'media_player.living_room', 'media_player.aaa_guest',
    ]);

    document.querySelector('.hd-detail')?.remove();
    const without = ctx();
    without.states = states;
    openEntityDetail('media_player.kitchen', without);
    expect(rooms()).toEqual([
      'media_player.kitchen', 'media_player.aaa_guest', 'media_player.living_room',
    ]);
  });
});
