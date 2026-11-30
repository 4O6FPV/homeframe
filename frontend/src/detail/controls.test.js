import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderDomainControls } from './controls.js';

function ctx() {
  return { callService: vi.fn().mockResolvedValue({}) };
}

function state(entityId, value, attributes = {}) {
  return { entity_id: entityId, state: value, attributes };
}

function render(entityId, value, attributes = {}, c = ctx()) {
  const node = renderDomainControls(entityId, state(entityId, value, attributes), c);
  document.body.replaceChildren(node);
  return { node, c };
}

/** Click the button whose accessible name matches. */
function press(node, name) {
  const match = [...node.querySelectorAll('button')].find(
    (button) =>
      button.getAttribute('aria-label') === name ||
      button.textContent.trim() === name ||
      button.getAttribute('title') === name,
  );
  if (!match) {
    throw new Error(
      `no control named ${name}; found: ${[...node.querySelectorAll('button')]
        .map((b) => b.getAttribute('aria-label') || b.textContent.trim())
        .join(', ')}`,
    );
  }
  match.click();
  return match;
}

beforeEach(() => {
  Element.prototype.setPointerCapture = vi.fn();
});

// --- FR-HA-9 ---------------------------------------------------------------

describe('unavailable entities', () => {
  it('say so instead of offering controls that would fire into the void', () => {
    const { node } = render('light.gone', 'unavailable');
    expect(node.textContent).toContain('unavailable');
    expect(node.querySelectorAll('button')).toHaveLength(0);
  });

  it('treats an entity with no state as unavailable', () => {
    const node = renderDomainControls('light.gone', null, ctx());
    expect(node.textContent).toContain('unavailable');
  });
});

// --- per-domain controls ----------------------------------------------------

describe('lights', () => {
  it('offers on and off', () => {
    const { node, c } = render('light.a', 'off');
    press(node, 'Turn on');
    expect(c.callService.mock.calls[0].slice(0, 2)).toEqual(['light', 'turn_on']);
  });

  it('offers a brightness slider when the light is on', () => {
    const { node } = render('light.a', 'on', { brightness: 128, supported_color_modes: ['brightness'] });
    expect(node.querySelector('[role="slider"]')).not.toBeNull();
  });

  it('does not offer brightness for a light that cannot dim', () => {
    // HA rejects `brightness` for an onoff-only light, so the slider would
    // move and nothing would happen — a control that lies.
    const { node } = render('light.a', 'on', { supported_color_modes: ['onoff'] });
    expect(node.querySelector('[role="slider"]')).toBeNull();
  });

  it('assumes a colour mode it has never heard of is dimmable', () => {
    // HA adds modes faster than we ship. A slider that turns out to do nothing
    // is a smaller problem than a dimmable light with no way to dim it.
    const { node } = render('light.a', 'on', { supported_color_modes: ['brand_new_mode'] });
    expect(node.querySelector('[role="slider"]')).not.toBeNull();
  });

  it('falls back to the reported level when the light declares no modes', () => {
    const { node } = render('light.a', 'on', { brightness: 128 });
    expect(node.querySelector('[role="slider"]')).not.toBeNull();
  });
});

describe('covers', () => {
  it('offers open, stop and close', () => {
    const { node, c } = render('cover.garage', 'closed');
    press(node, 'Open');
    press(node, 'Close');
    press(node, 'Stop');
    const services = c.callService.mock.calls.map((call) => call[1]);
    expect(services).toEqual(['open_cover', 'close_cover', 'stop_cover']);
  });

  it('offers a position slider when the cover reports one', () => {
    const { node } = render('cover.garage', 'open', { current_position: 40 });
    expect(node.querySelector('[role="slider"]')).not.toBeNull();
  });
});

describe('locks', () => {
  it('offers lock and unlock', () => {
    const { node, c } = render('lock.front', 'locked');
    press(node, 'Unlock');
    expect(c.callService.mock.calls[0].slice(0, 2)).toEqual(['lock', 'unlock']);
  });
});

describe('climate', () => {
  it('offers a setpoint control', () => {
    const { node } = render('climate.hallway', 'heat', {
      temperature: 70, current_temperature: 68, hvac_modes: ['off', 'heat'],
      min_temp: 45, max_temp: 90,
    });
    expect(node.textContent).toContain('68');
  });

  it('a nudge moves the readout, and travels like the thermostat tile (#113)', () => {
    // Low tier: the tween settles instantly, which is exactly the promised
    // behaviour — and what makes the destination assertable here.
    document.documentElement.dataset.tier = 'low';
    try {
      const { node, c } = render('climate.hallway', 'heat', {
        temperature: 70, hvac_modes: ['off', 'heat'],
      });
      press(node, '+');
      expect(node.querySelector('.hd-climate__target').textContent).toBe('70.5');
      expect(c.callService.mock.calls[0][2].serviceData).toEqual({ temperature: 70.5 });
    } finally {
      delete document.documentElement.dataset.tier;
    }
  });

  it('offers the modes the entity actually supports, not a fixed list', () => {
    const { node } = render('climate.hallway', 'heat', {
      hvac_modes: ['off', 'heat'], temperature: 70,
    });
    const text = node.textContent.toLowerCase();
    expect(text).toContain('heat');
    expect(text).not.toContain('dry');
  });
});

describe('media players', () => {
  it('offers transport controls', () => {
    const { node, c } = render('media_player.lr', 'playing', { volume_level: 0.4 });
    press(node, 'Pause');
    expect(c.callService.mock.calls[0][1]).toBe('media_play_pause');
  });

  it('offers a volume slider', () => {
    const { node } = render('media_player.lr', 'playing', { volume_level: 0.4 });
    expect(node.querySelector('[role="slider"]')).not.toBeNull();
  });

  it('reads Pause while the player is buffering', () => {
    // Batch 1a: the primary button is a phase, so the second a speaker spends
    // fetching a track no longer flips the glyph back to Play.
    const { node, c } = render('media_player.lr', 'buffering', { volume_level: 0.4 });
    press(node, 'Pause');
    expect(c.callService.mock.calls[0][1]).toBe('media_play_pause');
  });
});

describe('buttons, scenes and scripts', () => {
  it.each([
    ['button.doorbell', 'unknown', 'button', 'press'],
    ['input_button.x', 'unknown', 'input_button', 'press'],
    ['scene.movie', 'unknown', 'scene', 'turn_on'],
    ['script.night', 'off', 'script', 'turn_on'],
  ])('%s activates via %s.%s', (entityId, value, domain, service) => {
    const { node, c } = render(entityId, value);
    node.querySelector('button').click();
    expect(c.callService.mock.calls[0].slice(0, 2)).toEqual([domain, service]);
  });
});

// Every service name below is asserted against HA's own spelling, with a
// mocked callService only — nothing here may ever reach a live instance.

describe('vacuums (#133)', () => {
  it('offers start, pause and dock with HA’s own service names', () => {
    // vacuum.start / vacuum.pause / vacuum.return_to_base — the generic
    // toggle this used to fall through to called vacuum.turn_on/turn_off and
    // compared state === 'on', which is never true for cleaning/docked.
    const { node, c } = render('vacuum.robo', 'docked');
    press(node, 'Start');
    press(node, 'Pause');
    press(node, 'Dock');
    expect(c.callService.mock.calls.map((call) => call.slice(0, 2))).toEqual([
      ['vacuum', 'start'],
      ['vacuum', 'pause'],
      ['vacuum', 'return_to_base'],
    ]);
  });

  it('reflects the job in the primary button', () => {
    const { node } = render('vacuum.robo', 'cleaning');
    const primary = [...node.querySelectorAll('.hd-btn--primary')];
    expect(primary.map((b) => b.getAttribute('aria-label'))).toEqual(['Pause']);
  });

  it('a returning vacuum shows Dock as the job under way', () => {
    const { node } = render('vacuum.robo', 'returning');
    const primary = [...node.querySelectorAll('.hd-btn--primary')];
    expect(primary.map((b) => b.getAttribute('aria-label'))).toEqual(['Dock']);
  });
});

describe('valves (#133)', () => {
  it('offers open and close with the *_valve service names', () => {
    // valve.open_valve / valve.close_valve, mirroring the cover's *_cover
    // spellings. valve.turn_on does not exist and used to error on tap.
    const { node, c } = render('valve.water_main', 'closed');
    press(node, 'Open');
    press(node, 'Close');
    expect(c.callService.mock.calls.map((call) => call.slice(0, 2))).toEqual([
      ['valve', 'open_valve'],
      ['valve', 'close_valve'],
    ]);
  });

  it('offers a position slider when the valve reports one', () => {
    const { node } = render('valve.water_main', 'open', { current_position: 60 });
    expect(node.querySelector('[role="slider"]')).not.toBeNull();
  });

  it('reflects the state in the primary button', () => {
    const { node } = render('valve.water_main', 'open');
    const primary = [...node.querySelectorAll('.hd-btn--primary')];
    expect(primary.map((b) => b.getAttribute('aria-label'))).toEqual(['Open']);
  });
});

describe('alarm panels (#133)', () => {
  it('offers arm and disarm with the alarm_* service names', () => {
    // alarm_control_panel.alarm_arm_home / alarm_arm_away / alarm_disarm —
    // the alarm_ prefix is part of HA's service name.
    // alarm_control_panel.turn_on does not exist and used to error on tap.
    const { node, c } = render('alarm_control_panel.house', 'disarmed');
    press(node, 'Arm home');
    press(node, 'Arm away');
    press(node, 'Disarm');
    expect(c.callService.mock.calls.map((call) => call.slice(0, 2))).toEqual([
      ['alarm_control_panel', 'alarm_arm_home'],
      ['alarm_control_panel', 'alarm_arm_away'],
      ['alarm_control_panel', 'alarm_disarm'],
    ]);
  });

  it('reflects the armed state, and offers Disarm as the way out', () => {
    const armed = render('alarm_control_panel.house', 'armed_away');
    expect(
      [...armed.node.querySelectorAll('.hd-btn--primary')].map((b) => b.getAttribute('aria-label')),
    ).toEqual(['Arm away']);

    const disarmed = render('alarm_control_panel.house', 'disarmed');
    expect(
      [...disarmed.node.querySelectorAll('.hd-btn--primary')].map((b) =>
        b.getAttribute('aria-label')),
    ).toEqual(['Disarm']);
  });
});

// --- read-only domains (USER-REPORTED: the front door) ----------------------

describe('read-only domains offer no control', () => {
  // "you shouldnt click a front door open/close that makes no sense it should
  // just status report". A contact sensor and a plain sensor have no service —
  // the fall-through's homeassistant.turn_on/turn_off would fire into the void.
  it.each([
    ['binary_sensor.front_door_sensor_door', 'off', { device_class: 'door' }],
    ['binary_sensor.front_door_sensor_door', 'on', { device_class: 'door' }],
    ['sensor.living_room_temperature', '21.4', { unit_of_measurement: '°C' }],
  ])('%s (%s) renders zero buttons', (entityId, value, attributes) => {
    const { node } = render(entityId, value, attributes);
    expect(node.querySelectorAll('button')).toHaveLength(0);
    expect(node.classList.contains('hd-controls--readonly')).toBe(true);
  });

  it('still says so when a read-only entity is unavailable (guard order)', () => {
    // The unavailable guard runs before the report-only one, so a dead door
    // reads "unavailable" rather than a silent empty controls block.
    const { node } = render('binary_sensor.front_door_sensor_door', 'unavailable', {
      device_class: 'door',
    });
    expect(node.textContent).toContain('unavailable');
    expect(node.querySelectorAll('button')).toHaveLength(0);
  });
});

describe('unknown domains', () => {
  it('fall back to on/off rather than showing nothing', () => {
    // FR-W-3's spirit: a domain we have never heard of should still be
    // controllable, because HA adds them faster than we ship.
    const { node, c } = render('newthing.a', 'off');
    expect(node.querySelectorAll('button').length).toBeGreaterThan(0);
    node.querySelector('button').click();
    expect(c.callService).toHaveBeenCalled();
  });

  it('routes the fall-through through homeassistant.*, never a guessed service', () => {
    // homeassistant.turn_on / turn_off accept any entity target;
    // <domain>.turn_on is a guess, and the guess is how valve and alarm taps
    // used to call services that do not exist.
    const { node, c } = render('newthing.a', 'off');
    press(node, 'Turn on');
    press(node, 'Turn off');
    expect(c.callService.mock.calls.map((call) => call.slice(0, 2))).toEqual([
      ['homeassistant', 'turn_on'],
      ['homeassistant', 'turn_off'],
    ]);
  });

  it('handles an entity id with no domain at all', () => {
    const node = renderDomainControls('bare', state('bare', 'on'), ctx());
    expect(node).not.toBeNull();
  });
});

describe('the sheet’s controls are sized and stated for the wall (the sheet audit)', () => {
  it('the lock’s toggle is the .pri row', () => {
    const { node } = render('lock.front', 'locked');
    expect(node.querySelector('.hd-controls__row--pri')).not.toBeNull();
  });

  it('a held thermostat step repeats, and commits once on release', () => {
    vi.useFakeTimers();
    try {
      const { node, c } = render('climate.hallway', 'heat', {
        temperature: 70, hvac_modes: ['off', 'heat'], target_temp_step: 1,
      });
      const plus = node.querySelector('.hd-climate__step[aria-label="Warmer"]');
      plus.dispatchEvent(new MouseEvent('pointerdown', { button: 0, bubbles: true }));
      // Past the delay and two repeat beats: three steps, nothing sent yet.
      vi.advanceTimersByTime(400 + 320 * 2 + 10);
      expect(c.callService).not.toHaveBeenCalled();
      plus.dispatchEvent(new MouseEvent('pointerup', { bubbles: true }));
      expect(c.callService).toHaveBeenCalledTimes(1);
      expect(c.callService.mock.calls[0][2].serviceData).toEqual({ temperature: 73 });
    } finally {
      vi.useRealTimers();
    }
  });

  it('a heat/cool thermostat has a heat-to and a cool-to step, sent together', () => {
    const { node, c } = render('climate.house', 'heat_cool', {
      temperature: null, target_temp_low: 68, target_temp_high: 74,
      hvac_modes: ['off', 'heat_cool'], target_temp_step: 1,
    });
    const cool = node.querySelector('.hd-climate__step[aria-label="Cool to higher"]');
    cool.dispatchEvent(new MouseEvent('pointerdown', { button: 0, bubbles: true }));
    cool.dispatchEvent(new MouseEvent('pointerup', { bubbles: true }));
    expect(c.callService.mock.calls[0][2].serviceData).toEqual({
      target_temp_low: 68, target_temp_high: 75,
    });
    expect(node.textContent).toContain('Heat to');
  });

  it('a held step stops at the entity’s own range', () => {
    vi.useFakeTimers();
    try {
      const { node, c } = render('climate.hallway', 'heat', {
        temperature: 89, max_temp: 90, hvac_modes: ['heat'], target_temp_step: 1,
      });
      const plus = node.querySelector('.hd-climate__step[aria-label="Warmer"]');
      plus.dispatchEvent(new MouseEvent('pointerdown', { button: 0, bubbles: true }));
      vi.advanceTimersByTime(2000);
      plus.dispatchEvent(new MouseEvent('pointerup', { bubbles: true }));
      expect(c.callService.mock.calls[0][2].serviceData).toEqual({ temperature: 90 });
    } finally {
      vi.useRealTimers();
    }
  });

  it('a service button is busy while the call flies, then says how it went', async () => {
    let settle;
    const c = { callService: vi.fn(() => new Promise((resolve) => { settle = resolve; })) };
    const { node } = render('switch.lamp', 'off', {}, c);
    const on = press(node, 'Turn on');
    expect(on.getAttribute('aria-busy')).toBe('true');
    settle({});
    await Promise.resolve();
    await Promise.resolve();
    expect(on.getAttribute('aria-busy')).toBeNull();
    expect(on.dataset.result).toBe('success');
  });

  it('a failed call marks the button in error rather than saying nothing', async () => {
    const c = { callService: vi.fn(() => Promise.reject(new Error('nope'))) };
    const { node } = render('switch.lamp', 'off', {}, c);
    const on = press(node, 'Turn on');
    await Promise.resolve();
    await Promise.resolve();
    expect(on.dataset.result).toBe('error');
  });

  it('a slider says its number, and the number follows the device', () => {
    const { node } = render('cover.garage', 'open', { current_position: 40 });
    expect(node.querySelector('.hd-controls__value').textContent).toBe('40%');
  });

  it('a weather entity, a person and a tracker are readings, not switches', () => {
    for (const id of ['weather.home', 'person.alex', 'device_tracker.phone']) {
      const { node } = render(id, 'home');
      expect(node.querySelectorAll('button')).toHaveLength(0);
      expect(node.classList.contains('hd-controls--readonly')).toBe(true);
    }
  });
});
