/** The demo's stand-in server (demo/shim): its pure parts. */
import { describe, expect, it } from 'vitest';
import { eventsBetween, forecast, shifter, sunUp } from './time.js';
import { nextState } from './house.js';
import { requestKey } from './server.js';

describe('shifter', () => {
  const shift = shifter('2026-01-01T00:00:00+00:00', Date.parse('2026-01-03T00:00:00Z'));

  it('moves timestamps by how long ago the capture was', () => {
    expect(shift({ seen: '2026-01-01T10:00:00+00:00' }).seen).toBe('2026-01-03T10:00:00.000+00:00');
    expect(shift('2026-01-01T10:00:00Z')).toBe('2026-01-03T10:00:00.000Z');
    expect(shift({ d: '2026-01-01' }).d).toBe('2026-01-03');
  });

  it('moves epoch seconds and milliseconds near the capture, and nothing else', () => {
    const at = Date.parse('2026-01-01T00:00:00Z');
    expect(shift(at)).toBe(at + 2 * 86_400_000);
    expect(shift(at / 1000)).toBe(at / 1000 + 2 * 86_400);
    expect(shift(42)).toBe(42);
    expect(shift('Kitchen')).toBe('Kitchen');
  });
});

describe('the house', () => {
  const light = { entity_id: 'light.a', state: 'off', attributes: { brightness: 10 } };

  it('answers a call the way Home Assistant would (demo/house.py)', () => {
    expect(nextState('light', 'toggle', {}, light).state).toBe('on');
    expect(nextState('light', 'turn_off', {}, { ...light, state: 'on' }).attributes.brightness).toBeUndefined();
    const blind = { entity_id: 'cover.b', state: 'open', attributes: { current_position: 70 } };
    expect(nextState('cover', 'close_cover', {}, blind)).toMatchObject({ state: 'closed', attributes: { current_position: 0 } });
    expect(nextState('lock', 'unlock', {}, { entity_id: 'lock.f', state: 'locked', attributes: {} }).state).toBe('unlocked');
    expect(nextState('light', 'set_cover_position', {}, light)).toBeNull();
  });
});

describe('the visitor\'s day', () => {
  const noon = new Date(2026, 5, 12, 12, 0);

  it('puts the calendar on today, filtered by calendar and window', () => {
    const today = eventsBetween(['calendar.family'], new Date(2026, 5, 12, 0, 0).toISOString(),
      new Date(2026, 5, 13, 0, 0).toISOString(), noon);
    expect(today.map((e) => e.uid)).toEqual(['f1', 'f2']);
    expect(new Date(today[0].start).getHours()).toBe(15);
  });

  it('has a week of forecast and a sun that sets', () => {
    expect(forecast('daily', noon)).toHaveLength(7);
    expect(forecast('hourly', noon)).toHaveLength(24);
    expect(sunUp(noon)).toBe(true);
    expect(sunUp(new Date(2026, 5, 12, 23, 0))).toBe(false);
  });
});

describe('requestKey', () => {
  it('sorts the query and drops the volatile keys, as tools/demo/capture.py does', () => {
    expect(requestKey(new URL('http://x/api/a?b=2&a=1&_=9'))).toBe('/api/a?a=1&b=2');
    expect(requestKey(new URL('http://x/api/a'))).toBe('/api/a');
  });
});

describe('the house without Home Assistant', () => {
  it('has its own calendars, weather and list, and a board with nothing to control', async () => {
    const { standaloneBoard, standaloneStates, countdownsFrom, STANDALONE_BOARD } = await import('./server.js');
    const states = standaloneStates({ 'weather.forecast_home': { entity_id: 'weather.forecast_home', state: 'rainy', attributes: { temperature: 9 } } });
    expect(states['weather.homeframe']).toMatchObject({ state: 'rainy', attributes: { temperature: 9, source: 'open_meteo' } });
    expect(states['calendar.homeframe_family'].attributes.colour).toMatch(/^#/);
    const board = standaloneBoard({ id: 'livingroom-window', pages: [{ widgets: [{ type: 'window', config: { tiles: [{ kind: 'light' }] } }] }] });
    expect(board.id).toBe(STANDALONE_BOARD);
    expect(board.pages[0].widgets[0].config).toMatchObject({ tiles: [], todo: 'todo.homeframe_shopping', weather: { entity: 'weather.homeframe' } });
    const soon = countdownsFrom(new Date(2026, 11, 1));
    expect(soon.map((c) => [c.title, c.days, c.date])).toEqual([["Mia's birthday", 4, '2026-12-05'], ['Lisbon', 19, '2026-12-20']]);
  });
});
