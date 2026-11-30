import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  attachRingDrag,
  climateStep,
  applyModeLabels,
  REPEAT_DELAY_MS,
  REPEAT_INTERVAL_MS,
  tier1Widgets,
} from './tier1.js';
import { SPARK_POINTS } from './sparkline.js';

/**
 * jsdom implements `MouseEvent` but not `PointerEvent`, and the buttons listen
 * for pointer events specifically — a touch panel has no mouse. The shim
 * carries only what the handlers read.
 */
class TestPointerEvent extends MouseEvent {
  constructor(type, init = {}) {
    super(type, init);
    this.pointerId = init.pointerId ?? 1;
  }
}
const pointer = (type, init = {}) => new TestPointerEvent(type, { bubbles: true, ...init });


// --- a thermostat that is off (found on the real panel) ---------------------

describe('thermostat null handling', () => {
  const thermostat = tier1Widgets.find((w) => w.type === 'thermostat');

  function render(attributes, state = 'off') {
    const ctx = {
      config: { entity_id: 'climate.window_ac' },
      state: { entity_id: 'climate.window_ac', state, attributes },
      states: {},
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
    };
    return thermostat.render(ctx);
  }

  it('shows a dash, not "null°", when the setpoint is null', () => {
    // Home Assistant sends `temperature: null` for a climate entity that is
    // off. `null !== undefined` is true, so the old check rendered the string
    // "null°" in 40px type on the kitchen wall.
    const root = render({ temperature: null, current_temperature: 73 });
    expect(root.textContent).not.toContain('null');
    expect(root.textContent).toContain('—');
  });

  it('still shows the current temperature when the setpoint is null', () => {
    const root = render({ temperature: null, current_temperature: 73 });
    expect(root.textContent).toContain('73');
  });

  it('shows nothing rather than "now null°" when there is no reading', () => {
    const root = render({ temperature: null, current_temperature: null });
    expect(root.textContent).not.toContain('null');
  });

  it('renders a real setpoint normally', () => {
    const root = render({ temperature: 70, current_temperature: 68 }, 'heat');
    expect(root.textContent).toContain('70');
    expect(root.textContent).toContain('68');
  });

  it('survives attributes being absent entirely', () => {
    const root = render({});
    expect(root.textContent).not.toContain('null');
    expect(root.textContent).not.toContain('undefined');
  });

  it('survives a non-numeric setpoint', () => {
    const root = render({ temperature: 'unknown' });
    expect(root.textContent).toContain('—');
  });

  /* The artifact labels the big number and puts the room's reading on the
   * header line beside the mode. Ours had it the other way round — "Heat" on
   * the header and "now 87°" under the setpoint — so the card showed two
   * temperatures stacked with nothing saying which was which. */
  it('labels the setpoint "target" and puts the room reading on the header', () => {
    // One word under the number. "target · ring or −/+" measured 1.1-1.3x
    // the ring's diameter whenever the dial was height-bound (the desk House
    // page with the dock up) and drew across the arc; the manual moved to
    // the hint chip, where the hold's doorway already lives.
    const root = render({ temperature: 72, current_temperature: 71 }, 'heat');
    expect(root.querySelector('.hd-thermostat__current').textContent).toBe('target');
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Heat · now 71°');
    expect(root.querySelector('.hd-tile__hint').textContent).toBe('ring or −/+ · hold for modes');
  });

  it('leaves the room reading off the header when there is none', () => {
    const root = render({ temperature: 72, current_temperature: null }, 'heat');
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Heat');
  });

  /* The artifact's thermostat is three things: the mode and the room's reading
   * on the header, the setpoint between a minus and a plus, and the word
   * "target". Ours hung a mode strip and a humidity line in an aside beside
   * the dial, and on the desk's 5-column card that aside rendered as a narrow
   * vertical slab with two clipped glyphs in it. Both moved behind the hold,
   * where the sheet already builds a mode picker from `hvac_modes`. */
  it('carries no mode strip and no humidity line on the face', () => {
    const root = render(
      { temperature: 72, current_temperature: 71, current_humidity: 44,
        hvac_action: 'heating', hvac_modes: ['off', 'heat', 'cool'] },
      'heat',
    );
    expect(root.querySelectorAll('.hd-thermostat__mode')).toHaveLength(0);
    expect(root.querySelector('.hd-thermostat__detail').textContent).toBe('');
    expect(root.querySelector('.hd-thermostat__action').textContent).toBe('');
  });

  it('still shows them on a board that asks', () => {
    const ctx = {
      config: { entity_id: 'climate.window_ac', show_modes: true, show_detail: true },
      state: {
        entity_id: 'climate.window_ac',
        state: 'heat',
        attributes: { temperature: 72, current_temperature: 71, current_humidity: 44,
          hvac_action: 'heating', hvac_modes: ['off', 'heat', 'cool'] },
      },
      states: {},
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
    };
    const root = thermostat.render(ctx);
    expect(root.querySelectorAll('.hd-thermostat__mode').length).toBeGreaterThan(0);
    expect(root.querySelector('.hd-thermostat__detail').textContent).toBe('44% humidity');
  });
});


// --- the setpoint step (v2: one-gesture setpoint) ----------------------------

describe('climateStep', () => {
  it('defaults to a whole degree when the unit is °F and no step is declared', () => {
    // The bedside "three degrees warmer" cost six taps because a Fahrenheit
    // thermostat inherited the Celsius default of 0.5. The entity never names
    // its unit, but its own range does: no °C climate reaches past 50.
    expect(climateStep({ temperature: 68, min_temp: 45, max_temp: 90 })).toBe(1);
  });

  it('lets an entity-declared step win, whatever the unit', () => {
    expect(climateStep({ target_temp_step: 0.5, max_temp: 90 })).toBe(0.5);
    expect(climateStep({ target_temp_step: 2, max_temp: 35 })).toBe(2);
  });

  it('keeps half-degree steps in Celsius', () => {
    expect(climateStep({ temperature: 20, min_temp: 7, max_temp: 35 })).toBe(0.5);
  });

  it('infers from the setpoint when the entity reports no range', () => {
    expect(climateStep({ temperature: 68 })).toBe(1);
    expect(climateStep({ temperature: 21 })).toBe(0.5);
  });

  it('stays conservative when nothing gives the scale away', () => {
    expect(climateStep({})).toBe(0.5);
    expect(climateStep(undefined)).toBe(0.5);
    // A declared step of 0 is an integration lying, not a real step.
    expect(climateStep({ target_temp_step: 0, max_temp: 35 })).toBe(0.5);
  });
});

// --- hold-to-repeat on the setpoint (v2: one-gesture setpoint) ---------------

describe('a heat/cool thermostat (two set points)', () => {
  const thermostat = tier1Widgets.find((w) => w.type === 'thermostat');
  const attributes = {
    temperature: null, target_temp_low: 68, target_temp_high: 74, min_temp: 45, max_temp: 90,
  };

  function mount() {
    const ctx = {
      config: { entity_id: 'climate.house' },
      state: { entity_id: 'climate.house', state: 'heat_cool', attributes },
      states: {},
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
      notify: vi.fn(),
    };
    const root = thermostat.render(ctx);
    document.body.append(root);
    return { root, ctx };
  }

  afterEach(() => document.body.replaceChildren());

  it('shows both ends and steps heat-to, sending both in one call', () => {
    const { root, ctx } = mount();
    expect(root.querySelector('.hd-thermostat__target').textContent).toBe('68–74°');
    expect(root.querySelector('.hd-thermostat__current').textContent).toBe('heat to');
    const plus = root.querySelector("[aria-label='Increase']");
    plus.dispatchEvent(pointer('pointerdown'));
    plus.dispatchEvent(pointer('pointerup'));
    const sent = ctx.callService.mock.calls.filter(([, s]) => s === 'set_temperature');
    expect(sent.at(-1)[2].serviceData).toEqual({ target_temp_low: 69, target_temp_high: 74 });
  });

  it('a tap on the caption moves the cool-to end instead', () => {
    const { root, ctx } = mount();
    root.querySelector('.hd-thermostat__current').click();
    expect(root.querySelector('.hd-thermostat__current').textContent).toBe('cool to');
    const minus = root.querySelector("[aria-label='Decrease']");
    minus.dispatchEvent(pointer('pointerdown'));
    minus.dispatchEvent(pointer('pointerup'));
    const sent = ctx.callService.mock.calls.filter(([, s]) => s === 'set_temperature');
    expect(sent.at(-1)[2].serviceData).toEqual({ target_temp_low: 68, target_temp_high: 73 });
  });
});

describe('the thermostat +/- hold-to-repeat', () => {
  const thermostat = tier1Widgets.find((w) => w.type === 'thermostat');

  function mount(attributes = { temperature: 68, min_temp: 45, max_temp: 90 }) {
    const ctx = {
      config: { entity_id: 'climate.bedroom' },
      state: { entity_id: 'climate.bedroom', state: 'heat', attributes },
      states: {},
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
      notify: vi.fn(),
    };
    const root = thermostat.render(ctx);
    document.body.append(root);
    return {
      root,
      ctx,
      plus: root.querySelector("[aria-label='Increase']"),
      minus: root.querySelector("[aria-label='Decrease']"),
      readout: root.querySelector('.hd-thermostat__target'),
    };
  }

  const setpointCalls = (ctx) =>
    ctx.callService.mock.calls.filter(([, service]) => service === 'set_temperature');
  const lastSetpoint = (ctx) => setpointCalls(ctx).at(-1)[2].serviceData.temperature;

  afterEach(() => {
    document.body.replaceChildren();
    vi.useRealTimers();
  });

  it('a tap is one step and one call, at the °F default of a whole degree', () => {
    vi.useFakeTimers();
    const { ctx, plus, readout } = mount();
    plus.dispatchEvent(pointer('pointerdown'));
    plus.dispatchEvent(pointer('pointerup'));
    // The browser's trailing click (detail 1) must not re-run the gesture.
    plus.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 }));
    expect(readout.textContent).toBe('69°');
    expect(setpointCalls(ctx)).toHaveLength(1);
    expect(lastSetpoint(ctx)).toBe(69);
  });

  it('a hold repeats after the delay — and release still sends exactly one call', () => {
    vi.useFakeTimers();
    const { ctx, plus, readout } = mount();
    plus.dispatchEvent(pointer('pointerdown'));
    expect(readout.textContent).toBe('69°'); // the press itself is a step
    vi.advanceTimersByTime(REPEAT_DELAY_MS); // repeat engages
    vi.advanceTimersByTime(REPEAT_INTERVAL_MS * 3); // three repeats
    expect(readout.textContent).toBe('72°');
    // Nothing has been sent yet: the accumulate is local until release.
    expect(setpointCalls(ctx)).toHaveLength(0);
    plus.dispatchEvent(pointer('pointerup'));
    expect(setpointCalls(ctx)).toHaveLength(1);
    expect(lastSetpoint(ctx)).toBe(72);
  });

  it('the pointer leaving mid-hold stops the repeat and commits what was shown', () => {
    // A finger that slid off must not abandon the number the dial promised —
    // and must not keep counting either.
    vi.useFakeTimers();
    const { ctx, plus, readout } = mount();
    plus.dispatchEvent(pointer('pointerdown'));
    vi.advanceTimersByTime(REPEAT_DELAY_MS + REPEAT_INTERVAL_MS); // 1 + 1 steps
    plus.dispatchEvent(pointer('pointerleave'));
    expect(setpointCalls(ctx)).toHaveLength(1);
    expect(lastSetpoint(ctx)).toBe(70);
    vi.advanceTimersByTime(REPEAT_INTERVAL_MS * 10);
    expect(setpointCalls(ctx)).toHaveLength(1); // the repeat is dead
    expect(readout.textContent).toBe('70°');
  });

  it('pointercancel settles the same way', () => {
    vi.useFakeTimers();
    const { ctx, plus } = mount();
    plus.dispatchEvent(pointer('pointerdown'));
    vi.advanceTimersByTime(REPEAT_DELAY_MS);
    plus.dispatchEvent(pointer('pointercancel'));
    expect(setpointCalls(ctx)).toHaveLength(1);
    vi.advanceTimersByTime(REPEAT_INTERVAL_MS * 5);
    expect(setpointCalls(ctx)).toHaveLength(1);
  });

  it('rapid tap-tap-hold: every gesture accumulates, each sends one call', () => {
    vi.useFakeTimers();
    const { ctx, plus, readout } = mount();
    const tap = () => {
      plus.dispatchEvent(pointer('pointerdown'));
      plus.dispatchEvent(pointer('pointerup'));
    };
    tap(); // 69
    tap(); // 70 — accumulates on the local echo, not the stale socket state
    plus.dispatchEvent(pointer('pointerdown')); // 71
    vi.advanceTimersByTime(REPEAT_DELAY_MS + REPEAT_INTERVAL_MS * 2); // 72, 73
    plus.dispatchEvent(pointer('pointerup'));
    expect(readout.textContent).toBe('73°');
    expect(setpointCalls(ctx)).toHaveLength(3);
    expect(setpointCalls(ctx).map((c) => c[2].serviceData.temperature)).toEqual([69, 70, 73]);
  });

  it('a hold clamps at the entity’s own maximum instead of running past it', () => {
    vi.useFakeTimers();
    const { ctx, plus, readout } = mount({ temperature: 89, min_temp: 45, max_temp: 90 });
    plus.dispatchEvent(pointer('pointerdown'));
    vi.advanceTimersByTime(REPEAT_DELAY_MS + REPEAT_INTERVAL_MS * 8);
    plus.dispatchEvent(pointer('pointerup'));
    expect(readout.textContent).toBe('90°');
    expect(lastSetpoint(ctx)).toBe(90);
    expect(setpointCalls(ctx)).toHaveLength(1);
  });

  it('a Celsius thermostat still nudges by its half degree', () => {
    vi.useFakeTimers();
    const { ctx, minus } = mount({ temperature: 20, min_temp: 7, max_temp: 35 });
    minus.dispatchEvent(pointer('pointerdown'));
    minus.dispatchEvent(pointer('pointerup'));
    expect(lastSetpoint(ctx)).toBe(19.5);
  });

  it('a keyboard activation steps once and commits — the row is still a button', () => {
    vi.useFakeTimers();
    const { ctx, plus } = mount();
    // Enter/Space arrive as a click with detail 0 and no pointer gesture.
    plus.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 0 }));
    expect(setpointCalls(ctx)).toHaveLength(1);
    expect(lastSetpoint(ctx)).toBe(69);
  });

  it('a press on the button never reaches the tile underneath', () => {
    vi.useFakeTimers();
    const { root, plus } = mount();
    const seen = vi.fn();
    root.addEventListener('pointerdown', seen);
    plus.dispatchEvent(pointer('pointerdown'));
    plus.dispatchEvent(pointer('pointerup'));
    expect(seen).not.toHaveBeenCalled();
  });
});

// --- the cover's position (#89) ---------------------------------------------

describe('a cover puts its position where the layout can see it', () => {
  /**
   * Found on the desk House tab: the Garage Door tile printed "0%" straight
   * through the words "Garage Door".
   *
   * The percentage was a `.hd-cover__percent` positioned absolutely with
   * `top: calc(-44px * var(--hd-scale))` — reaching up out of the cover body
   * into the header, which it neither owns nor can measure. The offset was
   * picked at scale 1; at the desk's 2.2 it became -97px and landed on the name.
   *
   * The tile's own value slot is laid out by the container query that stacks the
   * name above the value, so a position that lives there cannot collide at any
   * card size. This asserts the position is in that slot and that no overlay
   * remains — the two facts that together make the class of bug impossible.
   */
  const cover = tier1Widgets.find((w) => w.type === 'cover');

  const render = (attributes, state = 'open') =>
    cover.render({
      config: { entity_id: 'cover.garage' },
      state: { entity_id: 'cover.garage', state, attributes },
      states: {},
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
    });

  it('has no absolutely positioned percentage overlay', () => {
    const root = render({ current_position: 40 });
    expect(root.querySelector('.hd-cover__percent')).toBeNull();
  });

  it('puts a mid-range position in the tile value', () => {
    const root = render({ current_position: 40 });
    expect(root.querySelector('.hd-tile__value').textContent).toBe('40% open');
  });

  it('says Closed rather than 0%', () => {
    // "0%" and "Closed" are the same fact. Printing both is what made the
    // overlay read as a rendering bug rather than a layout one.
    const root = render({ current_position: 0 }, 'closed');
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Closed');
  });

  it('says Open rather than 100%', () => {
    const root = render({ current_position: 100 });
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Open');
  });

  it('a strip button wears the round trip and how it ended', async () => {
    // Eight states: loading while the call is out, success for a moment
    // after, error when it fails — on the button that fired, not the tile.
    let settle;
    const ctx = {
      config: { entity_id: 'cover.garage' },
      state: { entity_id: 'cover.garage', state: 'open', attributes: { current_position: 40, supported_features: 15 } },
      states: {},
      actions: {},
      callService: vi.fn(() => new Promise((resolve) => { settle = resolve; })),
      notify: vi.fn(),
    };
    const root = cover.render(ctx);
    const stop = root.querySelector('.hd-iconbtn--stop');
    stop.click();
    expect(stop.getAttribute('aria-busy')).toBe('true');
    settle({});
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(stop.hasAttribute('aria-busy')).toBe(false);
    expect(stop.dataset.result).toBe('ok');

    ctx.callService = vi.fn(() => Promise.reject(new Error('no motor')));
    const open = root.querySelector('.hd-cover__buttons .hd-iconbtn');
    open.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(open.dataset.result).toBe('error');
    expect(ctx.notify).toHaveBeenCalledWith('no motor', 'error');
  });

  it('falls back to the state word when the cover reports no position', () => {
    // A cover with no position reports open/closed only; showing a percentage
    // would claim a precision it does not have.
    expect(
      render({}, 'open').querySelector('.hd-tile__value').textContent,
    ).toBe('Open');
    expect(
      render({}, 'closed').querySelector('.hd-tile__value').textContent,
    ).toBe('Closed');
  });
});


// --- the sensor sparkline (#117) ---------------------------------------------

describe('sensor sparkline', () => {
  const sensor = tier1Widgets.find((w) => w.type === 'sensor');

  const HISTORY = {
    history: [
      { s: '19.5', lu: 1_721_000_000 },
      { s: '21', lu: 1_721_003_600 },
      { s: '20.2', lu: 1_721_007_200 },
    ],
  };

  function makeCtx(config, history = HISTORY) {
    return {
      config: { entity_id: 'sensor.bedroom_temperature', ...config },
      state: {
        entity_id: 'sensor.bedroom_temperature',
        state: '20.2',
        attributes: { unit_of_measurement: '°C' },
      },
      states: {},
      actions: {},
      callService: vi.fn(),
      api: { getHistory: vi.fn().mockResolvedValue(history) },
    };
  }

  it('is opt-in: no history fetch, no spark element visible, by default', () => {
    const ctx = makeCtx({});
    const root = sensor.render(ctx);
    expect(ctx.api.getHistory).not.toHaveBeenCalled();
    expect(root.querySelector('.hd-sensor__spark').hidden).toBe(true);
  });

  it('fetches downsampled history and draws when enabled', async () => {
    const ctx = makeCtx({ sparkline: true });
    const root = sensor.render(ctx);
    await vi.waitFor(() => {
      if (!root.querySelector('.hd-spark')) throw new Error('not drawn');
    });
    expect(ctx.api.getHistory).toHaveBeenCalledWith(
      'sensor.bedroom_temperature', 24, { points: SPARK_POINTS },
    );
    expect(root.querySelector('.hd-sensor__spark').hidden).toBe(false);
    expect(root.querySelector('.hd-spark__dot')).not.toBeNull();
    expect(root.classList.contains('has-spark')).toBe(true);
  });

  it('honours a configured window, clamped to what the endpoint serves', async () => {
    const ctx = makeCtx({ sparkline: true, sparkline_hours: 5000 });
    sensor.render(ctx);
    await vi.waitFor(() => {
      if (!ctx.api.getHistory.mock.calls.length) throw new Error('no fetch');
    });
    expect(ctx.api.getHistory.mock.calls[0][1]).toBe(168);
  });

  it('collapses quietly when there is nothing honest to draw', async () => {
    // A text sensor, or an entity with no recorder: the sparkline is additive
    // decoration and the value above it is the tile's actual answer.
    const ctx = makeCtx({ sparkline: true }, { history: [] });
    const root = sensor.render(ctx);
    await vi.waitFor(() => {
      if (!ctx.api.getHistory.mock.calls.length) throw new Error('no fetch');
    });
    await Promise.resolve();
    expect(root.querySelector('.hd-sensor__spark').hidden).toBe(true);
  });

  it('survives the fetch failing', async () => {
    const ctx = makeCtx({ sparkline: true });
    ctx.api.getHistory = vi.fn().mockRejectedValue(new Error('503'));
    const root = sensor.render(ctx);
    await vi.waitFor(() => {
      if (!ctx.api.getHistory.mock.calls.length) throw new Error('no fetch');
    });
    await Promise.resolve();
    expect(root.querySelector('.hd-sensor__spark').hidden).toBe(true);
    expect(root.textContent).not.toContain('undefined');
  });

  it('renders without an api at all — the builder preview has no data plane', () => {
    const ctx = makeCtx({ sparkline: true });
    delete ctx.api;
    expect(() => sensor.render(ctx)).not.toThrow();
  });

  it('stops refreshing once destroyed', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const ctx = makeCtx({ sparkline: true });
      const root = sensor.render(ctx);
      root._destroy();
      ctx.api.getHistory.mockClear();
      await vi.advanceTimersByTimeAsync(11 * 60 * 1000);
      expect(ctx.api.getHistory).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });
});


// --- offline says offline (honest edge states) -------------------------------

describe('sensor offline branch', () => {
  const sensor = tier1Widgets.find((w) => w.type === 'sensor');

  function render(state, config = {}) {
    const ctx = {
      config: { entity_id: 'sensor.office_power', ...config },
      state,
      states: {},
      actions: {},
      callService: vi.fn(),
    };
    return sensor.render(ctx);
  }

  const dead = {
    entity_id: 'sensor.office_power',
    state: 'unavailable',
    attributes: { unit_of_measurement: 'W', friendly_name: 'Office Power' },
  };

  it('keeps the dash and names the reason, instead of a lone em dash', () => {
    // A bare "—" is indistinguishable from still-loading; a wall panel must
    // never be ambiguous about whether it is lying or waiting.
    const root = render(dead, { prominent: true });
    expect(root.querySelector('.hd-sensor__value').textContent).toBe('—');
    expect(root.querySelector('.hd-tile__value').textContent).toBe('offline');
    expect(root.classList.contains('is-unavailable')).toBe(true);
  });

  it('says offline on the plain (non-prominent) card too', () => {
    const root = render(dead);
    expect(root.querySelector('.hd-tile__value').textContent).toBe('offline');
  });

  it('the compact face hides its big-value node, so the body can stand down', () => {
    // The stylesheet stands the body down with `:not(:has(> :not([hidden])))`
    // — an empty string in a node that is still in flow does not match it,
    // and `flex: 1` on that empty box pinned the header to the top of a tall
    // card beside toggles wearing the full column (the Hallmark pass's
    // gallery row). Hidden as well as empty; prominent keeps it.
    const live = { ...dead, state: '319' };
    const compact = render(live);
    expect(compact.querySelector('.hd-sensor__value').hidden).toBe(true);
    expect(compact.querySelector('.hd-sensor__secondary').hidden).toBe(true);
    expect(compact.querySelector('.hd-sensor__spark').hidden).toBe(true);
    const prominent = render(live, { prominent: true });
    expect(prominent.querySelector('.hd-sensor__value').hidden).toBe(false);
    // And it follows the config across an update.
    sensor.update(prominent, { ...prominent._ctx, config: { entity_id: 'sensor.office_power' } });
    expect(prominent.querySelector('.hd-sensor__value').hidden).toBe(true);
  });

  it('treats a state that never arrived the same way', () => {
    const root = render(null, { prominent: true });
    expect(root.querySelector('.hd-sensor__value').textContent).toBe('—');
    expect(root.querySelector('.hd-tile__value').textContent).toBe('offline');
  });

  it('does not let a live status entity contradict a dead sensor', () => {
    // "Charging" under a dead power sensor would be the tile arguing with
    // itself; the sensor's own unavailability is the news.
    const ctx = {
      config: { entity_id: 'sensor.office_power', prominent: true, status_entity: 'sensor.plug' },
      state: dead,
      states: { 'sensor.plug': { entity_id: 'sensor.plug', state: 'Charging', attributes: {} } },
      actions: {},
      callService: vi.fn(),
    };
    const root = sensor.render(ctx);
    expect(root.querySelector('.hd-tile__value').textContent).toBe('offline');
  });

  it('a live sensor is untouched — value large, no offline text', () => {
    const root = render(
      { entity_id: 'sensor.office_power', state: '319', attributes: { unit_of_measurement: 'W' } },
      { prominent: true },
    );
    expect(root.querySelector('.hd-sensor__value').textContent).toBe('319 W');
    expect(root.textContent).not.toContain('offline');
  });

  it('unknown stays "Unknown" — a value HA cannot supply, not a dead entity', () => {
    const root = render({ entity_id: 'sensor.office_power', state: 'unknown', attributes: {} });
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Unknown');
  });

  it('recovers in place when the entity comes back', () => {
    const root = render(dead, { prominent: true });
    sensor.update(root, {
      config: { entity_id: 'sensor.office_power', prominent: true },
      state: { entity_id: 'sensor.office_power', state: '42', attributes: { unit_of_measurement: 'W' } },
      states: {},
    });
    expect(root.querySelector('.hd-sensor__value').textContent).toBe('42 W');
    expect(root.textContent).not.toContain('offline');
    expect(root.classList.contains('is-unavailable')).toBe(false);
  });
});

// --- mode chips: the word fits whole or the chip goes icon-only --------------

describe('thermostat mode labels never ellipsize', () => {
  const thermostat = tier1Widgets.find((w) => w.type === 'thermostat');

  function renderModes(hvac_modes) {
    const ctx = {
      // Explicit: the artifact's thermostat has no mode strip on the face, so
      // the default is off and a board that wants one asks. What this suite is
      // about is how a chip behaves once it exists.
      config: { entity_id: 'climate.bedroom', show_modes: true },
      state: {
        entity_id: 'climate.bedroom',
        state: 'heat',
        attributes: { hvac_modes, temperature: 70, current_temperature: 68 },
      },
      states: {},
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
    };
    const root = thermostat.render(ctx);
    return root.querySelector('.hd-thermostat__modes');
  }

  /* The measure is synchronous now: it runs at the head of the thermostat's
   * `_fitPlan`, once per fit pass, where the strip's height is settled before
   * the ladder reads it. There is no frame to stub out any more. */
  const fitNow = (modes, overflows) => applyModeLabels(modes, overflows);

  const labelsOf = (modes) =>
    [...modes.querySelectorAll('.hd-thermostat__mode-label')].map((n) => n.textContent);

  it('renders every mode with its whole word in the DOM', () => {
    const modes = renderModes(['off', 'heat', 'cool', 'heat_cool']);
    expect(labelsOf(modes)).toEqual(['off', 'heat', 'cool', 'heat cool']);
  });

  it('never produces a text node ending in an ellipsis, even at zero width', () => {
    // The narrowest container there is: every label overflows. The designed
    // fallback is icon-only — the word leaves whole, it is never truncated.
    const modes = renderModes(['off', 'heat', 'cool', 'heat_cool', 'dry', 'fan_only']);
    fitNow(modes, () => true);
    for (const chip of modes.querySelectorAll('.hd-thermostat__mode')) {
      expect(chip.classList.contains('is-icon-only')).toBe(true);
    }
    const walker = document.createTreeWalker(modes, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      expect(walker.currentNode.nodeValue.endsWith('…')).toBe(false);
      expect(walker.currentNode.nodeValue.endsWith('...')).toBe(false);
    }
    // And the words themselves are still whole underneath the class.
    expect(labelsOf(modes)).toContain('heat cool');
  });

  it('drops only the chip whose own word does not fit', () => {
    // Per-chip room, not aside width: "Heat" fits an 85px column where
    // "Heat cool" does not, and they must stop rendering identically.
    const modes = renderModes(['heat', 'heat_cool']);
    fitNow(modes, (label) => label.textContent.length > 4);
    const [heat, heatCool] = modes.querySelectorAll('.hd-thermostat__mode');
    expect(heat.classList.contains('is-icon-only')).toBe(false);
    expect(heatCool.classList.contains('is-icon-only')).toBe(true);
  });

  it('lets a word earn its way back when the room returns', () => {
    // The measure runs with every chip un-marked first — a hidden label
    // reports zero width, and keying off that would make icon-only a one-way
    // door.
    const modes = renderModes(['heat', 'heat_cool']);
    fitNow(modes, () => true);
    fitNow(modes, () => false);
    for (const chip of modes.querySelectorAll('.hd-thermostat__mode')) {
      expect(chip.classList.contains('is-icon-only')).toBe(false);
    }
  });

  it('keeps the accessible name whatever the layout decided', () => {
    const modes = renderModes(['heat', 'heat_cool']);
    fitNow(modes, () => true);
    const chips = [...modes.querySelectorAll('.hd-thermostat__mode')];
    expect(chips.map((c) => c.getAttribute('aria-label'))).toEqual(['heat', 'heat cool']);
  });

  it('watches its box once, through the tile, and never the aside', () => {
    /* Contract §5: the nine private loops fold into `_fitPlan`. The
     * thermostat owned one of them, on its aside. The tile's own observer
     * already watches the root (`keepFitted`, core/fit.js:246) and the
     * aside's width is a function of the tile's, so the private loop was the
     * same question asked a frame later and out of step with the ladder. */
    const real = globalThis.ResizeObserver;
    const observed = [];
    class Counting {
      constructor() { this.nodes = []; }
      observe(node) { observed.push(node); }
      disconnect() {}
      unobserve() {}
    }
    globalThis.ResizeObserver = Counting;
    let modes;
    try {
      modes = renderModes(['off', 'heat', 'cool']);
    } finally {
      globalThis.ResizeObserver = real;
    }
    const root = modes.closest('.hd-tile');
    expect(observed).toEqual([root]);
    expect(observed).not.toContain(root.querySelector('.hd-thermostat__aside'));
  });

  it('survives an empty or missing modes node', () => {
    expect(() => applyModeLabels(null)).not.toThrow();
    const modes = renderModes([]);
    expect(() => fitNow(modes, () => true)).not.toThrow();
  });
});

// --- the button's confirm guard ---------------------------------------------

describe('the button confirm guard', () => {
  /* "Confirm before running" used to be honoured only by an `onAction` hook
   * that nothing called, so a guarded script ran on first tap. The guard now
   * rides the tap action itself, through `runAction` — the path taps actually
   * travel. */
  const button = tier1Widgets.find((w) => w.type === 'button');

  function tapped(overrides = {}) {
    const ctx = {
      config: { entity_id: 'script.movie_night', confirm: true },
      state: {
        entity_id: 'script.movie_night',
        state: 'off',
        attributes: { friendly_name: 'Movie night' },
      },
      states: {},
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
      confirm: vi.fn().mockResolvedValue(true),
      ...overrides,
    };
    const root = button.render(ctx);
    root.setPointerCapture = vi.fn();
    document.body.append(root);
    root.dispatchEvent(pointer('pointerdown', { clientX: 10, clientY: 10 }));
    root.dispatchEvent(pointer('pointerup', { clientX: 10, clientY: 10 }));
    return { ctx, root };
  }

  it('asks first — with the entity name — and runs on yes', async () => {
    const { ctx, root } = tapped();
    await vi.waitFor(() => {
      if (!ctx.callService.mock.calls.length) throw new Error('not settled');
    });
    expect(ctx.confirm).toHaveBeenCalledWith('Run Movie night?', { requirePin: false });
    expect(ctx.callService.mock.calls[0].slice(0, 2)).toEqual(['script', 'turn_on']);
    root.remove();
  });

  it('a refusal runs nothing', async () => {
    const { ctx, root } = tapped({ confirm: vi.fn().mockResolvedValue(false) });
    await vi.waitFor(() => {
      if (!ctx.confirm.mock.calls.length) throw new Error('not asked');
    });
    // Let the refused branch settle before asserting the negative.
    await Promise.resolve();
    await Promise.resolve();
    expect(ctx.callService).not.toHaveBeenCalled();
    root.remove();
  });

  it('an unguarded button still fires on first tap', async () => {
    const { ctx, root } = tapped({
      config: { entity_id: 'script.movie_night', confirm: false },
    });
    await vi.waitFor(() => {
      if (!ctx.callService.mock.calls.length) throw new Error('not settled');
    });
    expect(ctx.confirm).not.toHaveBeenCalled();
    expect(ctx.callService.mock.calls[0].slice(0, 2)).toEqual(['script', 'turn_on']);
    root.remove();
  });

  it('an author-configured tap action outranks the guard default', () => {
    const { root } = tapped({ actions: { tap: { action: 'navigate', navigation_path: 'x' } } });
    expect(root._ctx.actions.tap).toEqual({ action: 'navigate', navigation_path: 'x' });
    root.remove();
  });
});

// --- the D instrument additions: ring drag and the window unit's power -------

describe('the thermostat ring is the control, not a chart', () => {
  class TestPointerEvent extends MouseEvent {
    constructor(type, init = {}) { super(type, init); this.pointerId = init.pointerId ?? 1; }
  }
  const fire = (node, type, x, y) =>
    node.dispatchEvent(new TestPointerEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y }));

  const readoutAt = () => {
    const node = document.createElement('div');
    node.getBoundingClientRect = () => ({ left: 0, top: 0, width: 200, height: 200, right: 200, bottom: 200 });
    document.body.append(node);
    return node;
  };

  it('a drag that starts on the band previews along the sweep and commits once on release', () => {
    const node = readoutAt();
    const preview = vi.fn();
    const commit = vi.fn();
    attachRingDrag(node, { band: [0.55, 1.3], preview, commit });
    // Down on the left rim (radius 1.0), travel upward along the ring.
    fire(node, 'pointerdown', 5, 100);
    fire(node, 'pointermove', 8, 60);   // > 8px — engages
    fire(node, 'pointermove', 30, 25);
    fire(node, 'pointerup', 30, 25);
    expect(preview.mock.calls.length).toBeGreaterThan(0);
    for (const [fraction] of preview.mock.calls) {
      expect(fraction).toBeGreaterThanOrEqual(0);
      expect(fraction).toBeLessThanOrEqual(1);
    }
    expect(commit).toHaveBeenCalledTimes(1);
  });

  it('a press in the middle of the dial is not a drag — the hold must win', () => {
    const node = readoutAt();
    const preview = vi.fn();
    const commit = vi.fn();
    attachRingDrag(node, { band: [0.55, 1.3], preview, commit });
    fire(node, 'pointerdown', 100, 100); // dead centre — radius 0
    fire(node, 'pointermove', 120, 120);
    fire(node, 'pointerup', 120, 120);
    expect(preview).not.toHaveBeenCalled();
    expect(commit).not.toHaveBeenCalled();
  });

  it('a tap on the band (no travel) commits nothing', () => {
    const node = readoutAt();
    const preview = vi.fn();
    const commit = vi.fn();
    attachRingDrag(node, { band: [0.55, 1.3], preview, commit });
    fire(node, 'pointerdown', 5, 100);
    fire(node, 'pointerup', 5, 100);
    expect(commit).not.toHaveBeenCalled();
  });
});

describe("the window unit's power button", () => {
  const thermostat = tier1Widgets.find((w) => w.type === 'thermostat');
  const ctxFor = (state, overrides = {}) => ({
    config: { entity_id: 'climate.window_ac', name: 'AC', show_power: true, power_mode: 'cool' },
    state,
    states: { 'climate.window_ac': state },
    actions: {},
    callService: vi.fn().mockResolvedValue({}),
    ...overrides,
  });
  const off = { entity_id: 'climate.window_ac', state: 'off',
    attributes: { hvac_modes: ['off', 'cool', 'fan_only'], temperature: 70, current_temperature: 72, min_temp: 60, max_temp: 86 } };
  const cooling = { ...off, state: 'cool', attributes: { ...off.attributes, hvac_action: 'cooling' } };

  it('starts the configured mode from off, and reads as the invitation', () => {
    const ctx = ctxFor(off);
    const root = thermostat.render(ctx);
    const power = root.querySelector('.hd-thermostat__power');
    expect(power.classList.contains('is-running')).toBe(false);
    expect(power.getAttribute('aria-label')).toBe('Turn on');
    power.click();
    expect(ctx.callService).toHaveBeenCalledWith('climate', 'set_hvac_mode', {
      target: { entity_id: 'climate.window_ac' },
      serviceData: { hvac_mode: 'cool' },
    });
  });

  it('stops a running unit, and wears the running state', () => {
    const ctx = ctxFor(cooling);
    const root = thermostat.render(ctx);
    const power = root.querySelector('.hd-thermostat__power');
    expect(power.classList.contains('is-running')).toBe(true);
    power.click();
    expect(ctx.callService).toHaveBeenCalledWith('climate', 'set_hvac_mode', {
      target: { entity_id: 'climate.window_ac' },
      serviceData: { hvac_mode: 'off' },
    });
  });

  it('the central thermostat shows no power button at all', () => {
    const ctx = ctxFor(cooling, { config: { entity_id: 'climate.window_ac', name: 'Heat' } });
    const root = thermostat.render(ctx);
    expect(root.querySelector('.hd-thermostat__power')).toBeNull();
  });

  it('the header says what the unit is doing, not only what it wants', () => {
    const root = thermostat.render(ctxFor(cooling));
    expect(root.querySelector('.hd-tile__value').textContent).toContain('cooling');
    expect(root.querySelector('.hd-tile__value').textContent).toContain('now 72°');
  });

  it('the hold hint chip is on the card, and carries the ring manual', () => {
    const root = thermostat.render(ctxFor(off));
    expect(root.querySelector('.hd-tile__hint').textContent).toBe('ring or −/+ · hold for modes');
  });
});

