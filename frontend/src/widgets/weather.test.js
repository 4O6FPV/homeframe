/**
 * What the weather card says, as opposed to how it is shaped.
 *
 * The fit tests next door assert that it does not spill; these assert that the
 * words on it are true and in the artifact's places. Both gaps found here were
 * invisible to every structural check: the card measured perfectly and read
 * wrong.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { tier2Widgets } from './tier2.js';

const weatherWidget = tier2Widgets.find((w) => w.type === 'weather');

const sky = (attributes) => ({
  entity_id: 'weather.forecast_home',
  state: 'sunny',
  attributes: { friendly_name: 'Forecast Home', temperature: 82, ...attributes },
});

const inside = {
  entity_id: 'sensor.office_temperature',
  state: '90',
  attributes: { friendly_name: 'Office Temperature', unit_of_measurement: '°F' },
};

/* Daylight, stated rather than assumed.
 *
 * `conditionLabel` reads the phase — "sunny" is "Sunny" by day and "Clear"
 * after dark — and with no `sun.sun` in the states it falls back to the wall
 * clock. So this file passed all afternoon and failed at nine in the evening,
 * which is the worst kind of test: one that reports a defect that is not there
 * and only during the hours you are most likely to be shipping. */
const DAYLIGHT = { 'sun.sun': { entity_id: 'sun.sun', state: 'above_horizon', attributes: {} } };

function renderCard({ config = {}, attributes = {}, states = {} } = {}) {
  const state = sky(attributes);
  const ctx = {
    config: { entity_id: 'weather.forecast_home', ...config },
    state,
    states: { 'weather.forecast_home': state, ...DAYLIGHT, ...states },
    actions: {},
    callService: vi.fn(),
    notify: vi.fn(),
    openMoreInfo: vi.fn(),
    api: { getForecast: vi.fn().mockResolvedValue([]) },
  };
  const root = weatherWidget.render(ctx);
  document.body.append(root);
  return root;
}

const text = (root, selector) => root.querySelector(selector)?.textContent ?? null;
const blockLabels = (root) =>
  [...root.querySelectorAll('.hd-weather__k')].map((n) => n.textContent);

beforeEach(() => document.body.replaceChildren());

describe('the weather card names two different places', () => {
  it('puts the weather’s own place in the header and the room on the reading', () => {
    // The artifact's desk card: "Home · Sunny" across the top, OUTSIDE and
    // OFFICE beneath. Ours printed the room in both, so the card said which
    // room it was standing in twice and never said where the weather was —
    // `name` was the only string a board hands this widget and it was doing
    // both jobs.
    const root = renderCard({
      config: { name: 'Office', inside_entity: 'sensor.office_temperature' },
      states: { 'sensor.office_temperature': inside },
    });

    expect(text(root, '.hd-tile__name')).toBe('Home');
    expect(blockLabels(root)).toEqual(['Outside', 'Office']);
  });

  it('falls back to the board’s name only when the entity has none', () => {
    const root = renderCard({ config: { name: 'Office' }, attributes: { friendly_name: '' } });
    expect(text(root, '.hd-tile__name')).toBe('Office');
  });

  it('says "Inside" rather than repeating the house’s own name', () => {
    const root = renderCard({
      config: { name: 'Home', inside_entity: 'sensor.office_temperature' },
      states: { 'sensor.office_temperature': inside },
    });
    expect(blockLabels(root)).toEqual(['Outside', 'Inside']);
  });

  it('shows one reading when no room sensor is named', () => {
    const root = renderCard({ config: { name: 'Office' } });
    expect(blockLabels(root)).toEqual(['Outside']);
    expect(root.querySelector('.hd-weather__rule')).toBeNull();
  });
});

describe('the qualifier under the outdoor figure', () => {
  it('prefers the apparent temperature, the way the artifact does', () => {
    const root = renderCard({ attributes: { apparent_temperature: 78.4 } });
    expect(text(root, '.hd-weather__sub')).toBe('Sunny · feels 78°');
  });

  it('falls back to the wind, because this house’s forecast has no "feels like"', () => {
    // `weather.forecast_home` publishes temperature, humidity, dew point and
    // wind — and no `apparent_temperature` at all. The card printed a bare
    // "Sunny" on the desk for as long as it has existed, and no structural
    // check could see it: a qualifier that is one word instead of three is
    // still a qualifier.
    const root = renderCard({ attributes: { wind_speed: 4.47, wind_speed_unit: 'mph' } });
    expect(text(root, '.hd-weather__sub')).toBe('Sunny · 4 mph wind');
  });

  it('does not invent a "feels like" from the numbers it does have', () => {
    // A heat index derived from the dew point is a specific formula with a
    // specific validity range, and a number labelled "feels" that this house's
    // weather service never said is a number nobody can check.
    const root = renderCard({ attributes: { dew_point: 55, humidity: 28 } });
    expect(text(root, '.hd-weather__sub')).toBe('Sunny');
  });

  it('labels the room reading with its humidity', () => {
    const root = renderCard({
      config: { name: 'Office', inside_entity: 'sensor.office_temperature' },
      attributes: { humidity: 28 },
      states: { 'sensor.office_temperature': inside },
    });
    const subs = [...root.querySelectorAll('.hd-weather__sub')].map((n) => n.textContent);
    expect(subs[1]).toBe('28% humidity');
  });
});


describe('a forecast that fails to load', () => {
  /* One failed call at boot — the card mounts before the socket is necessarily
   * up — used to blank the strip and then wait out the full fifteen-minute
   * refresh. Meanwhile the same API answered a hand-made call with six days,
   * instantly. Two separate faults: throwing away what it had, and not coming
   * back for a quarter of an hour. */
  it('keeps the days it already had rather than blanking the strip', async () => {
    const days = [
      { datetime: '2026-07-15T12:00:00', condition: 'sunny', temperature: 82, templow: 68 },
      { datetime: '2026-07-16T12:00:00', condition: 'cloudy', temperature: 73, templow: 61 },
    ];
    const getForecast = vi.fn()
      .mockResolvedValueOnce(days)
      .mockRejectedValue(new Error('socket closed'));
    const state = sky({});
    const ctx = {
      config: { entity_id: 'weather.forecast_home' },
      state,
      states: { 'weather.forecast_home': state, ...DAYLIGHT },
      actions: {},
      callService: vi.fn(),
      notify: vi.fn(),
      openMoreInfo: vi.fn(),
      api: { getForecast },
    };
    const root = weatherWidget.render(ctx);
    document.body.append(root);
    await vi.waitFor(() => {
      if (!root.querySelector('.hd-weather__period')) throw new Error('no days yet');
    });
    expect(root.querySelectorAll('.hd-weather__period')).toHaveLength(2);

    // A later refresh fails; the days must survive it.
    await root._refs.load();
    expect(root.querySelectorAll('.hd-weather__period')).toHaveLength(2);
  });

  it('renders no empty strip when it has never had a forecast', async () => {
    const state = sky({});
    const root = weatherWidget.render({
      config: { entity_id: 'weather.forecast_home' },
      state,
      states: { 'weather.forecast_home': state, ...DAYLIGHT },
      actions: {},
      callService: vi.fn(),
      notify: vi.fn(),
      openMoreInfo: vi.fn(),
      api: { getForecast: vi.fn().mockRejectedValue(new Error('nope')) },
    });
    document.body.append(root);
    await vi.waitFor(() => {
      if (!root.querySelector('.hd-weather__forecast')) throw new Error('no strip');
    });
    // Empty rather than absent: the stylesheet hides `:empty` and re-centres
    // the reading, so an unloadable forecast is a shorter card, not a hole.
    expect(root.querySelector('.hd-weather__forecast').children).toHaveLength(0);
  });
});
